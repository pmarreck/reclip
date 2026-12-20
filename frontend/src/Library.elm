module Library exposing (Msg, Phase, State, controls, init, update, view)

import Api
import Html exposing (Html, button, div, input, option, select, span, text)
import Html.Attributes exposing (attribute, class, disabled, id, type_, value)
import Html.Events exposing (onClick, onInput)
import Http
import Json.Decode as D exposing (Decoder, field)
import Json.Encode as E
import Media exposing (Cache, fmtSize)
import Url


type alias State =
    { age : String, unit : String, phase : Phase, serial : Int, stats : String, message : String }


type Phase
    = Idle
    | Confirm Action
    | Pending


type Action
    = Clear Bool
    | Purge Int
    | Delete String String
    | Pin String Bool
    | Reveal String


type Msg
    = Age String
    | Unit String
    | Ask Action
    | Run Action
    | Cancel
    | End Int Action (Result Api.Problem String)
    | Stats Int (Result Api.Problem String)


init : ( State, Cmd Msg )
init =
    ( State "30" "days" Idle 0 "" "", stats 0 )


stats : Int -> Cmd Msg
stats serial =
    Api.get "cache/stats" (D.map2 (\used free -> fmtSize used ++ " used · " ++ fmtSize free ++ " free on disk") (field "used_mb" D.float) (field "disk_free_mb" D.float)) (Stats serial)


days : String -> Int
days unit =
    case unit of
        "weeks" ->
            7

        "months" ->
            30

        _ ->
            1


command : Action -> Int -> Cmd Msg
command action serial =
    let
        respond : Result Api.Problem String -> Msg
        respond =
            End serial action

        entry : String -> String
        entry hash =
            "cache/entry/" ++ Url.percentEncode hash

        success : Decoder String
        success =
            D.map (always "") Api.ok
    in
    case action of
        Delete hash _ ->
            Api.request "DELETE" (entry hash) Http.emptyBody success respond

        Pin hash pinned ->
            Api.post (entry hash ++ "/pin") [ ( "pinned", E.bool pinned ) ] success respond

        Reveal hash ->
            Api.post (entry hash ++ "/reveal") [] success respond

        Clear keep ->
            Api.post "cache/clear" [ ( "keep_pinned", E.bool keep ) ] success respond

        Purge count ->
            Api.post "cache/purge"
                [ ( "older_than_days", E.int count ) ]
                (D.map3 (\_ removed freed -> "Purged " ++ String.fromInt removed ++ " entries. Freed " ++ fmtSize freed ++ ".") Api.ok (field "removed" D.int) (field "freed_mb" D.float))
                respond


update : Msg -> State -> ( State, Cmd Msg, Bool )
update msg state =
    let
        set : State -> ( State, Cmd Msg, Bool )
        set changed =
            ( changed, Cmd.none, False )
    in
    case msg of
        Age age ->
            set { state | age = age }

        Unit unit ->
            set { state | unit = unit }

        Cancel ->
            set { state | phase = Idle }

        Ask action ->
            set { state | phase = Confirm action }

        Run action ->
            ( { state | phase = Pending, message = "", serial = state.serial + 1 }, command action (state.serial + 1), False )

        End serial action result ->
            if serial /= state.serial then
                set state

            else
                case result of
                    Err problem ->
                        set { state | phase = Idle, message = Api.explain problem }

                    Ok info ->
                        ( { state | phase = Idle, message = info }
                        , stats serial
                        , case action of
                            Reveal _ ->
                                False

                            _ ->
                                True
                        )

        Stats serial result ->
            if serial /= state.serial then
                set state

            else
                case result of
                    Err problem ->
                        set { state | stats = Api.explain problem }

                    Ok info ->
                        set { state | stats = info }


btn : State -> String -> Msg -> Html Msg
btn state name msg =
    button [ disabled (state.phase /= Idle), class "card-dl-btn card-btn-alt", onClick msg ] [ text name ]


controls : State -> Float -> String -> String -> Cache -> Html Msg
controls state now platform url cache =
    div [ class "card-actions cache-controls" ]
        [ span [] [ text (fmtSize cache.size ++ " · " ++ Media.age now cache.access) ]
        , btn state
            (if cache.pinned then
                "Pinned"

             else
                "Pin"
            )
            (Run (Pin cache.hash (not cache.pinned)))
        , btn state "Delete" (Ask (Delete cache.hash url))
        , if platform == "linux" || platform == "darwin" then
            btn state
                (if platform == "darwin" then
                    "Show in Finder"

                 else
                    "Open Folder"
                )
                (Run (Reveal cache.hash))

          else
            text ""
        ]


question : Action -> String
question action =
    case action of
        Clear keep ->
            if keep then
                "Clear all unpinned entries?"

            else
                "Clear the entire cache, including pinned entries?"

        Delete _ url ->
            "Delete this cached entry? " ++ url

        Purge count ->
            "Delete unpinned entries unused for " ++ String.fromInt count ++ " days?"

        _ ->
            ""


view : Int -> State -> Html Msg
view count state =
    div [ id "clear-all-bar" ]
        [ if count == 0 then
            text ""

          else
            let
                amount : Int
                amount =
                    Maybe.withDefault 0 (String.toInt state.age) * days state.unit
            in
            div [ class "card-actions" ]
                [ text (String.fromInt count ++ " cached · " ++ state.stats)
                , input [ id "purge-count", type_ "number", attribute "min" "1", attribute "aria-label" "Purge entries older than", value state.age, onInput Age ] []
                , select [ id "purge-unit", attribute "aria-label" "Age unit", onInput Unit ] (List.map (\unit -> option [ value unit ] [ text unit ]) [ "days", "weeks", "months" ])
                , button [ class "card-dl-btn card-btn-alt", disabled (amount <= 0 || state.phase /= Idle), onClick (Ask (Purge amount)) ] [ text "Purge older" ]
                , btn state "Clear unpinned" (Ask (Clear True))
                , btn state "Clear all" (Ask (Clear False))
                ]
        , case state.phase of
            Confirm action ->
                div [ class "confirm", attribute "role" "alert" ]
                    [ text (question action), button [ onClick Cancel ] [ text "Cancel" ], button [ onClick (Run action) ] [ text "Confirm" ] ]

            Pending ->
                text "Updating cache…"

            Idle ->
                span [ attribute "role" "status" ] [ text state.message ]
        ]
