module Actions exposing (Action, Editor, Msg, Parameter, Registry, Run, State, buttons, registry, update, view)

import Api
import Dict exposing (Dict)
import Html exposing (Html, button, div, form, input, label, span, text, textarea)
import Html.Attributes exposing (attribute, class, disabled, placeholder, required, rows, title, type_, value)
import Html.Events exposing (onClick, onInput, onSubmit)
import Http
import Json.Decode as D exposing (Decoder, field, string)
import Json.Encode as E
import Url.Builder


type alias Action =
    { key : String, name : String, params : List Parameter }


type alias Parameter =
    { name : String, label : String, required : Bool }


type alias Registry =
    { actions : List Action, warning : String }


registry : Decoder Registry
registry =
    D.map2 Registry
        (field "actions"
            (D.list
                (D.map3 Action
                    (field "id" string)
                    (field "name" string)
                    (field "params" (D.list (D.map3 Parameter (field "name" string) (field "label" string) (field "required" D.bool))))
                )
            )
        )
        (Api.defaultString "last_error")


type alias Prompt =
    { system : String, user : String, tokens : List ( String, String ), overridden : Bool }


promptDecoder : Decoder Prompt
promptDecoder =
    D.map4 Prompt
        (D.at [ "template", "system" ] string)
        (D.at [ "template", "user" ] string)
        (field "tokens" (D.list (D.map2 Tuple.pair (field "name" string) (field "description" string))))
        (field "overridden" D.bool)


type Editor
    = Parameters Action
    | Loading Int Action
    | Editing Action Prompt
    | Failed Action Api.Problem


type Msg
    = Choose Action
    | Edit Action
    | Reset Action
    | Loaded Int (Result Api.Problem Prompt)
    | System String
    | User String
    | Close
    | Param String String
    | Submit


type alias Run =
    { key : String, params : Dict String String, extra : List ( String, E.Value ) }


type alias State a =
    { a | editor : Maybe Editor, params : Dict String String, url : String }


load : String -> Int -> Action -> State a -> ( State a, Cmd Msg, Maybe Run )
load method serial action state =
    ( { state | editor = Just (Loading serial action) }, Api.request method ("prompt" ++ Url.Builder.toQuery [ Url.Builder.string "url" state.url, Url.Builder.string "key" action.key ]) Http.emptyBody promptDecoder (Loaded serial), Nothing )


update : Int -> Msg -> State a -> ( State a, Cmd Msg, Maybe Run )
update serial msg state =
    let
        set : Maybe Editor -> ( State a, Cmd Msg, Maybe Run )
        set editor =
            ( { state | editor = editor }, Cmd.none, Nothing )

        run : Action -> List ( String, E.Value ) -> ( State a, Cmd Msg, Maybe Run )
        run action extra =
            let
                fieldValue : Parameter -> String
                fieldValue param =
                    Dict.get param.name state.params |> Maybe.withDefault "" |> String.trim
            in
            if List.any (\param -> param.required && fieldValue param == "") action.params then
                ( state, Cmd.none, Nothing )

            else
                ( { state | editor = Nothing }, Cmd.none, Just (Run action.key (List.map (\param -> ( param.name, fieldValue param )) action.params |> Dict.fromList) extra) )
    in
    case ( msg, state.editor ) of
        ( Choose action, _ ) ->
            if List.isEmpty action.params then
                run action []

            else if state.editor == Just (Parameters action) then
                set Nothing

            else
                set (Just (Parameters action))

        ( Edit action, Just (Editing current _) ) ->
            if current.key == action.key then
                set Nothing

            else
                load "GET" serial action state

        ( Edit action, _ ) ->
            load "GET" serial action state

        ( Reset action, _ ) ->
            load "DELETE" serial action state

        ( Loaded id result, Just (Loading expected action) ) ->
            if id /= expected then
                ( state, Cmd.none, Nothing )

            else
                case result of
                    Err error ->
                        set (Just (Failed action error))

                    Ok prompt ->
                        set (Just (Editing action prompt))

        ( Param key raw, _ ) ->
            ( { state | params = Dict.insert key raw state.params }, Cmd.none, Nothing )

        ( System raw, Just (Editing action prompt) ) ->
            set (Just (Editing action { prompt | system = raw, overridden = True }))

        ( User raw, Just (Editing action prompt) ) ->
            set (Just (Editing action { prompt | user = raw, overridden = True }))

        ( Submit, Just (Parameters action) ) ->
            run action []

        ( Submit, Just (Editing action prompt) ) ->
            run action [ ( "prompt", E.object [ ( "system", E.string prompt.system ), ( "user", E.string prompt.user ) ] ) ]

        ( Close, _ ) ->
            set Nothing

        _ ->
            ( state, Cmd.none, Nothing )


buttons : (String -> Bool) -> List Action -> List (Html Msg)
buttons busy actions =
    let
        pair : Action -> Html Msg
        pair action =
            span [ class "action-pair" ]
                [ button
                    [ class "card-dl-btn card-btn-alt"
                    , disabled (busy action.key)
                    , onClick (Choose action)
                    , title
                        (if action.key == "speakers" then
                            "Do an extra pass to identify individual speakers when there are more than 1."

                         else
                            action.name
                        )
                    ]
                    [ text action.name ]
                , button [ class "card-dl-btn card-btn-alt prompt-edit-btn", title ("Edit the " ++ action.name ++ " prompt for this video"), attribute "aria-label" ("Edit " ++ action.name ++ " prompt"), onClick (Edit action) ] [ text "✎" ]
                ]
    in
    List.map pair (Action "speakers" "Diarize" [] :: actions)


view : State a -> Html Msg
view state =
    let
        paramInput : Parameter -> Html Msg
        paramInput param =
            input [ placeholder param.label, attribute "aria-label" param.label, required param.required, onInput (Param param.name), value (Dict.get param.name state.params |> Maybe.withDefault "") ] []

        cancel : Html Msg
        cancel =
            button [ type_ "button", class "card-dl-btn card-btn-alt", onClick Close ] [ text "Cancel" ]
    in
    case state.editor of
        Nothing ->
            text ""

        Just (Parameters action) ->
            form [ class "translate-panel", onSubmit Submit ] (List.map paramInput action.params ++ [ button [ class "card-dl-btn card-btn-alt" ] [ text action.name ] ])

        Just (Loading _ _) ->
            div [ class "prompt-editor" ] [ text "Loading prompt…", cancel ]

        Just (Failed action problem) ->
            div [ class "prompt-editor" ] [ text (Api.explain problem), button [ onClick (Edit action) ] [ text "Retry" ], cancel ]

        Just (Editing action prompt) ->
            form [ class "prompt-editor", onSubmit Submit ]
                [ div []
                    [ text
                        ("Prompt for "
                            ++ action.name
                            ++ ", this video only"
                            ++ (if prompt.overridden then
                                    " (edited)"

                                else
                                    " (default)"
                               )
                        )
                    ]
                , div [ class "prompt-tokens" ] (List.map (\( name, desc ) -> span [ class "prompt-token", title desc ] [ text ("{" ++ name ++ "}") ]) prompt.tokens)
                , label [] [ text "System", textarea [ rows 8, onInput System, value prompt.system ] [] ]
                , label [] [ text "User", textarea [ rows 3, onInput User, value prompt.user ] [] ]
                , div [ class "card-actions" ]
                    (List.map paramInput action.params
                        ++ [ button [ class "card-dl-btn" ] [ text "Run" ], button [ class "card-dl-btn card-btn-alt", type_ "button", disabled (not prompt.overridden), onClick (Reset action) ] [ text "Reset to default" ], cancel ]
                    )
                ]
