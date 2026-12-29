module Settings exposing (Msg, Panel, Service, State, configure, init, platform, summary, update, view)

import Api
import Device
import Html exposing (Html, button, div, node, p, text, textarea)
import Html.Attributes exposing (attribute, class, id, value)
import Html.Events exposing (on, onClick, onInput)
import Json.Decode as D exposing (Decoder, bool, field, string)
import Json.Encode as E
import Media


type alias Service =
    { platform : String, supported : Bool, installed : Bool, running : Bool, supervised : Bool }


type alias Config =
    { path : String, content : String }


type alias State =
    { summary : String, service : Maybe Service, panel : Panel, serial : Int, message : String }


type Panel
    = Closed
    | Opening
    | Editing Config
    | Waiting Config
    | Restarting
    | Stopped


type Action
    = Write
    | Install
    | Remove
    | Restart
    | Stop


type Msg
    = Configured Int (Result Api.Problem String)
    | ServiceInfo Int (Result Api.Problem Service)
    | Open
    | Loaded Int (Result Api.Problem Config)
    | Input String
    | Close
    | Apply Action
    | Applied Int Action (Result Api.Problem ())
    | Ping Int Int
    | Pong Int Int (Result Api.Problem Service)


platform : State -> String
platform state =
    if state.summary == "" then
        ""

    else
        Maybe.map .platform state.service |> Maybe.withDefault ""


serviceDecoder : Decoder Service
serviceDecoder =
    D.map5 Service (field "platform" string) (field "supported" bool) (field "installed" bool) (field "running" bool) (field "is_running_as_service" bool)


summary : Decoder String
summary =
    D.map6 (\path used free count stt llm -> "Cache " ++ path ++ " · " ++ Media.fmtSize used ++ " used · " ++ Media.fmtSize free ++ " free · " ++ String.fromInt count ++ " entries · STT " ++ stt ++ " · LLM " ++ llm)
        (D.at [ "cache", "location" ] string)
        (D.at [ "cache", "used_mb" ] D.float)
        (D.at [ "cache", "disk_free_mb" ] D.float)
        (D.at [ "cache", "entry_count" ] D.int)
        (field "stt_host" string)
        (field "llm_host" string)


init : State
init =
    State "" Nothing Closed 0 ""


configure : String -> State -> ( State, Cmd Msg )
configure info state =
    if info == "" || state.summary /= "" then
        ( { state | summary = info }, Cmd.none )

    else
        update (Configured state.serial (Ok info)) state


update : Msg -> State -> ( State, Cmd Msg )
update msg state =
    let
        idle : ( State, Cmd Msg )
        idle =
            ( state, Cmd.none )

        next : Int
        next =
            state.serial + 1

        valid : Int -> ( State, Cmd Msg ) -> ( State, Cmd Msg )
        valid serial pair =
            if serial == state.serial then
                pair

            else
                idle

        fail : Api.Problem -> ( State, Cmd Msg )
        fail problem =
            ( { state | message = Api.explain problem }, Cmd.none )

        service : Int -> Cmd Msg
        service serial =
            Api.get "service" serviceDecoder (ServiceInfo serial)
    in
    case msg of
        Configured serial result ->
            valid serial
                (case result of
                    Err (Api.Rejected 403 _) ->
                        idle

                    Err problem ->
                        fail problem

                    Ok info ->
                        ( { state | summary = info }, service serial )
                )

        ServiceInfo serial result ->
            valid serial
                (case result of
                    Ok info ->
                        ( { state | service = Just info }, Cmd.none )

                    Err problem ->
                        fail problem
                )

        Open ->
            ( { state | panel = Opening, serial = next, message = "" }, Cmd.batch [ Device.modal True, service next, Api.get "settings" (D.map2 Config (field "path" string) (field "content" string)) (Loaded next) ] )

        Loaded serial result ->
            valid serial
                (case result of
                    Ok config ->
                        ( { state | panel = Editing config }, Cmd.none )

                    Err problem ->
                        ( { state | panel = Closed, message = Api.explain problem }, Device.modal False )
                )

        Input raw ->
            case state.panel of
                Editing config ->
                    ( { state | panel = Editing { config | content = raw } }, Cmd.none )

                _ ->
                    idle

        Close ->
            case state.panel of
                Closed ->
                    idle

                _ ->
                    ( { state | panel = Closed, serial = next, message = "" }, Device.modal False )

        Apply action ->
            case state.panel of
                Editing config ->
                    let
                        submit : String -> List ( String, E.Value ) -> Cmd Msg
                        submit path fields =
                            Api.post path fields Api.ok (Applied next action)
                    in
                    ( { state | panel = Waiting config, serial = next, message = "Working…" }
                    , case action of
                        Write ->
                            submit "settings" [ ( "content", E.string config.content ) ]

                        Install ->
                            submit "service/install" []

                        Remove ->
                            submit "service/uninstall" []

                        Restart ->
                            submit "restart" []

                        Stop ->
                            submit "restart" []
                    )

                _ ->
                    idle

        Applied serial action result ->
            case state.panel of
                Waiting config ->
                    valid serial
                        (case result of
                            Err problem ->
                                ( { state | panel = Editing config, message = Api.explain problem }, Cmd.none )

                            Ok () ->
                                case action of
                                    Write ->
                                        ( { state | panel = Closed, message = "", serial = next }, Cmd.batch [ Device.modal False, Api.get "config" summary (Configured next) ] )

                                    Install ->
                                        ( { state | panel = Editing config }, Api.later 0 (Apply Restart) )

                                    Remove ->
                                        ( { state | panel = Editing config, message = "Service removed." }, service serial )

                                    Stop ->
                                        ( { state | panel = Stopped, message = "Server stopped. Relaunch with python app.py." }, Cmd.none )

                                    Restart ->
                                        ( { state | panel = Restarting, message = "Waiting for the server…" }, Api.later 1500 (Ping serial 30) )
                        )

                _ ->
                    idle

        Ping serial remaining ->
            valid serial ( state, Api.get "service" serviceDecoder (Pong serial remaining) )

        Pong serial remaining result ->
            valid serial
                (case result of
                    Ok _ ->
                        ( state, Device.reload )

                    Err problem ->
                        if remaining > 1 then
                            ( state, Api.later 1000 (Ping serial (remaining - 1)) )

                        else
                            fail problem
                )


serviceView : Service -> Html Msg
serviceView info =
    let
        action : String -> Action -> Html Msg
        action name command =
            button [ class "card-dl-btn card-btn-alt", onClick (Apply command) ] [ text name ]
    in
    if info.supported then
        div [ id "service-section" ]
            [ p []
                [ text
                    ("Service · "
                        ++ info.platform
                        ++ (if info.installed then
                                " · installed"

                            else
                                " · not installed"
                           )
                        ++ (if info.running then
                                " · running"

                            else
                                " · inactive"
                           )
                    )
                ]
            , div [ class "card-actions" ]
                [ if info.supervised then
                    action "Restart Server" Restart

                  else
                    action
                        (if info.installed then
                            "Hand off to service"

                         else
                            "Install & hand off"
                        )
                        Install
                , if info.installed || info.supervised then
                    action "Uninstall" Remove

                  else
                    Html.details [] [ Html.summary [] [ text "Stop foreground server…" ], p [] [ text "You will need to relaunch with python app.py." ], action "Stop Server" Stop ]
                ]
            , p [ class "hint" ] [ text "Hand off installs the service with the current RECLIP_* variables and PATH, then exits this foreground process. After a restart the page reloads when the service responds." ]
            ]

    else
        p [] [ text ("Service management unavailable on " ++ info.platform) ]


view : State -> Html Msg
view state =
    div [ id "configFooter", class "footer" ]
        [ text state.summary
        , if state.summary == "" then
            text ""

          else
            button [ class "card-dl-btn card-btn-alt", onClick Open ] [ text "Settings" ]
        , if state.panel == Closed then
            text state.message

          else
            text ""
        , node "dialog"
            [ id "settings-modal", attribute "aria-label" "Settings", on "close" (D.succeed Close) ]
            [ div [ class "modal" ]
                [ div [ class "modal-header" ] [ spanTitle, button [ class "modal-close", attribute "aria-label" "Close", onClick Close ] [ text "×" ] ]
                , p [ attribute "role" "status" ] [ text state.message ]
                , case state.panel of
                    Opening ->
                        text "Loading settings…"

                    Editing config ->
                        div [ class "modal-body" ]
                            [ p [ class "hint" ] [ text "Edit KEY=VALUE settings. Use ${VAR} or ${VAR:-default} for interpolation. Changes apply within about 5 seconds. Restart the server after changing cache_dir." ]
                            , textarea [ id "settings-textarea", class "modal-textarea", attribute "aria-label" "Configuration", value config.content, onInput Input ] []
                            , div [ class "modal-footer" ] [ div [ class "modal-path" ] [ text config.path ], div [ class "modal-actions" ] [ button [ class "card-dl-btn", onClick (Apply Write) ] [ text "Save" ], button [ class "card-dl-btn card-btn-alt", onClick Close ] [ text "Cancel" ] ] ]
                            , Maybe.map serviceView state.service |> Maybe.withDefault (text "")
                            ]

                    _ ->
                        text ""
                ]
            ]
        ]


spanTitle : Html Msg
spanTitle =
    div [ class "modal-title" ] [ text "Settings" ]
