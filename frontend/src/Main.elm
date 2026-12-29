module Main exposing (FetchState, Model, Msg, main)

import Actions
import Api
import Browser
import Card exposing (Card)
import Device
import Dict exposing (Dict)
import Html exposing (Html, article, button, div, p, text, textarea)
import Html.Attributes exposing (attribute, class, disabled, id, placeholder, rows, value)
import Html.Events exposing (onClick, onInput, preventDefaultOn)
import Html.Keyed
import Html.Lazy
import Job
import Json.Decode as D
import Json.Encode as E
import Library
import Media exposing (Format(..), Media)
import Settings
import Task
import Time
import Updates


type alias Model =
    { draft : String, format : Format, error : String, fetch : FetchState, queue : List String, top : Int, cards : Dict Int Card, order : List Int, registry : Actions.Registry, settings : Settings.State, library : Library.State, revision : Int, now : Float, updates : Updates.State, videoFailed : Bool }


type FetchState
    = Idle
    | Loading Int String


type Msg
    = Edit String
    | Select Format
    | Fetch
    | Stop
    | Reset
    | Info Int (Result Api.Problem (List ( String, Media )))
    | Act Int Card.Msg
    | Batch String
    | DeviceEvent D.Value
    | Configure Settings.Msg
    | Cache Library.Msg
    | Listed Int (Result Api.Problem ( List ( String, Media, Media.Cache ), String, String ))
    | Registered (Result Api.Problem Actions.Registry)
    | Clock Time.Posix
    | AppUpdate Updates.Msg
    | VideoFailed Bool


main : Program D.Value Model Msg
main =
    Browser.element { init = init, update = update, view = view, subscriptions = subscriptions }


subscriptions : Model -> Sub Msg
subscriptions model =
    Sub.batch [ Device.events DeviceEvent, Sub.map AppUpdate (Updates.subscriptions model.updates) ]


working : FetchState -> Dict Int Card -> Bool
working fetch cards =
    fetch /= Idle || List.any (\card -> List.any Job.pending (Dict.values card.jobs)) (Dict.values cards)


updateStatus : Updates.State -> FetchState -> Dict Int Card -> Html Msg
updateStatus state fetch cards =
    Html.map AppUpdate (Updates.view (working fetch cards) state)


init : D.Value -> ( Model, Cmd Msg )
init flags =
    let
        ( updates, check ) =
            Updates.init flags
    in
    ( Model "" Video "" Idle [] 0 Dict.empty [] (Actions.Registry [] "") Settings.init Library.init 0 0 updates False
    , Cmd.batch [ Cmd.map AppUpdate check, entries 0, Api.get "actions" Actions.registry Registered, Task.perform Clock Time.now ]
    )


entries : Int -> Cmd Msg
entries serial =
    Api.get "cache/entries?workspace=1"
        (D.map3 (\items stats config -> ( items, stats, config ))
            Media.cacheDecoder
            (Api.valueOr "" "stats" Library.summary)
            (Api.valueOr "" "config" Settings.summary)
        )
        (Listed serial)


fetchNext : Model -> ( Model, Cmd Msg )
fetchNext model =
    case model.queue of
        [] ->
            ( { model | fetch = Idle }, Cmd.none )

        url :: rest ->
            let
                serial : Int
                serial =
                    model.top + 1

                body : List ( String, E.Value )
                body =
                    [ ( "url", E.string url ) ]
            in
            ( { model | queue = rest, fetch = Loading serial url, top = serial }
            , if String.contains "list=" url || String.contains "/sets/" url then
                Api.post "playlist" body Media.playlistDecoder (Info serial)

              else
                Api.post "info" body (D.map (\media -> [ ( url, media ) ]) Media.decoder) (Info serial)
            )



-- @big_o {"function":"Main.insert","id":"insert_card","n":"cards","work":"tree levels","model":"O(log n)"}


insert : Maybe Media.Cache -> ( String, Media ) -> Model -> Model
insert cache ( url, media ) model =
    let
        serial : Int
        serial =
            model.top + 1
    in
    { model
        | top = serial
        , cards = Dict.insert serial (Card.init serial url media cache) model.cards
        , order = serial :: model.order
    }



-- Preserve card IDs across cache refreshes. Build both lists by prepending
-- and join once, avoiding a copy of the whole list for every entry.
-- @big_o {"function":"Main.refresh","id":"refresh_cache","n":"existing and incoming cards","work":"dictionary operations and comparisons","model":"O(n log n)"}


refresh : List ( String, Media, Media.Cache ) -> Model -> ( Model, Cmd Msg )
refresh items model =
    let
        existing : Dict String Card
        existing =
            Dict.values model.cards |> List.filterMap (\card -> Maybe.map (\cache -> ( cache.hash, card )) card.cache) |> Dict.fromList

        fresh : Dict Int Card
        fresh =
            Dict.filter (\_ card -> card.cache == Nothing) model.cards

        add : ( String, Media, Media.Cache ) -> Model -> Model
        add ( url, media, cache ) acc =
            case Dict.get cache.hash existing of
                Just card ->
                    { acc | cards = Dict.insert card.id { card | cache = Just cache } acc.cards, order = card.id :: acc.order }

                Nothing ->
                    insert (Just cache) ( url, media ) acc

        next : Model
        next =
            List.foldr add { model | cards = fresh, order = [] } items
    in
    ( { next | order = List.filter (\key -> Dict.member key fresh) model.order ++ next.order }, Dict.diff model.cards next.cards |> Dict.values |> List.map Card.release |> Cmd.batch )


change : Int -> Card.Msg -> Model -> ( Model, Cmd Msg )
change key event model =
    case Dict.get key model.cards of
        Just card ->
            let
                ( next, cmd ) =
                    Card.update model.format event card
            in
            ( { model | cards = Dict.insert key next model.cards }, Cmd.map (Act key) cmd )

        Nothing ->
            case event of
                Card.Reply _ _ (Device.Heard (Ok (Job.Finished output))) ->
                    ( model, Device.release (Job.Complete output) )

                _ ->
                    ( model, Cmd.none )


update : Msg -> Model -> ( Model, Cmd Msg )
update msg model =
    case msg of
        VideoFailed failed ->
            ( { model | videoFailed = failed }, Cmd.none )

        Edit draft ->
            ( { model | draft = draft, error = "" }, Cmd.none )

        Select format ->
            ( { model | format = format }, Cmd.none )

        Clock time ->
            ( { model | now = toFloat (Time.posixToMillis time) / 1000 }, Cmd.none )

        Fetch ->
            case Media.urls model.draft of
                Err error ->
                    ( { model | error = error }, Cmd.none )

                Ok urls ->
                    fetchNext { model | queue = urls, error = "" }

        Stop ->
            ( { model | queue = [], fetch = Idle, error = "Stopped fetching. Server work may continue." }, Cmd.none )

        Reset ->
            let
                ( kept, removed ) =
                    Dict.partition (\_ card -> card.cache /= Nothing) model.cards
            in
            ( { model | cards = kept, order = List.filter (\key -> Dict.member key kept) model.order, draft = "", format = Video, queue = [], fetch = Idle, error = "" }, Cmd.batch (List.map Card.release (Dict.values removed)) )

        Info serial result ->
            case model.fetch of
                Idle ->
                    ( model, Cmd.none )

                Loading expected url ->
                    if expected /= serial then
                        ( model, Cmd.none )

                    else
                        case result of
                            Err problem ->
                                fetchNext { model | error = model.error ++ "\n" ++ url ++ " · " ++ Api.explain problem }

                            Ok [] ->
                                fetchNext { model | error = model.error ++ "\nNo media found in " ++ url }

                            Ok items ->
                                fetchNext (List.foldr (insert Nothing) model items)

        Registered result ->
            case result of
                Ok registry ->
                    ( { model | registry = registry }, Cmd.none )

                Err problem ->
                    ( { model | registry = Actions.Registry [] (Api.explain problem) }, Cmd.none )

        Listed serial result ->
            if serial /= model.revision then
                ( model, Cmd.none )

            else
                case result of
                    Err problem ->
                        ( { model | error = Api.explain problem }, Cmd.none )

                    Ok ( items, stats, config ) ->
                        let
                            library : Library.State
                            library =
                                model.library

                            ( settings, configure ) =
                                Settings.configure config model.settings

                            ( next, release ) =
                                refresh items { model | library = { library | stats = stats }, settings = settings }
                        in
                        ( next, Cmd.batch [ release, Cmd.map Configure configure ] )

        Act key event ->
            change key event model

        Batch key ->
            let
                submit : Int -> Card -> ( Model, Cmd Msg ) -> ( Model, Cmd Msg )
                submit _ card ( acc, cmd ) =
                    if Card.ready card && not (Card.busy key card) then
                        let
                            ( next, command ) =
                                change card.id (Card.Start key) acc
                        in
                        ( next, Cmd.batch [ cmd, command ] )

                    else
                        ( acc, cmd )
            in
            Dict.foldl submit ( model, Cmd.none ) model.cards

        DeviceEvent raw ->
            case D.decodeValue Device.decode raw of
                Err problem ->
                    ( { model | error = Api.explain (Api.Invalid problem) }, Cmd.none )

                Ok ( key, op, ( serial, reply ) ) ->
                    change key (Card.Reply op serial reply) model

        AppUpdate event ->
            let
                ( updates, cmd ) =
                    Updates.update (working model.fetch model.cards) event model.updates
            in
            ( { model | updates = updates }, Cmd.map AppUpdate cmd )

        Configure event ->
            let
                ( settings, cmd ) =
                    Settings.update event model.settings
            in
            ( { model | settings = settings }, Cmd.map Configure cmd )

        Cache event ->
            let
                ( library, cmd, reload ) =
                    Library.update event model.library
            in
            if reload then
                ( { model | library = library, revision = model.revision + 1 }, Cmd.batch [ Cmd.map Cache cmd, entries (model.revision + 1) ] )

            else
                ( { model | library = library }, Cmd.map Cache cmd )


enter : D.Decoder ( Msg, Bool )
enter =
    D.map3 (\key shift composing -> key == "Enter" && not shift && not composing) (D.field "key" D.string) (D.field "shiftKey" D.bool) (D.field "isComposing" D.bool)
        |> D.andThen
            (\submit ->
                if submit then
                    D.succeed ( Fetch, True )

                else
                    D.fail "Normal editing"
            )


cardView : Format -> List Actions.Action -> Library.State -> Float -> String -> Card -> ( String, Html Msg )
cardView format actions library now platform card =
    ( String.fromInt card.id, Html.Lazy.lazy6 cardBody format actions library now platform card )


cardBody : Format -> List Actions.Action -> Library.State -> Float -> String -> Card -> Html Msg
cardBody format actions library now platform card =
    article
        [ class
            (if card.cache == Nothing then
                "card"

             else
                "card cached"
            )
        ]
        [ Html.map (Act card.id) (Html.Lazy.lazy3 Card.view format actions card)
        , case card.cache of
            Nothing ->
                text ""

            Just cache ->
                Html.map Cache (Library.controls library now platform card.url cache)
        ]



-- Keep the history subtree independent of draft edits and update checks.
-- @big_o {"function":"Main.results","id":"history_render","n":"cards","work":"ordered dictionary lookups","model":"O(n log n)"}


results : Format -> List Actions.Action -> Library.State -> Float -> String -> Dict Int Card -> List Int -> Html Msg
results format actions library now platform byId order =
    let
        batch : String -> String -> Html Msg
        batch key label =
            button [ class "card-dl-btn", onClick (Batch key) ] [ text label ]

        cards : List Card
        cards =
            List.filterMap (\key -> Dict.get key byId) order
    in
    div [ class "results" ]
        [ Html.map Cache (Library.view (List.length (List.filter (\card -> card.cache /= Nothing) cards)) library)
        , if List.length (List.filter Card.ready cards) > 1 then
            div [ class "card-actions" ]
                [ batch Card.download "Download All"
                , batch "transcribe" "Transcribe All"
                , if List.any (\a -> a.key == "summarize") actions then
                    batch "summarize" "Summarize All"

                  else
                    text ""
                ]

          else
            text ""
        , Html.Keyed.node "div" [ class "cards", id "cards" ] (List.map (cardView format actions library now platform) cards)
        ]


player : Bool -> Html Msg
player failed =
    Html.node "dialog"
        [ id "playback", attribute "aria-label" "Video player", Html.Events.on "close" (D.succeed (VideoFailed False)) ]
        [ Html.video
            [ Html.Attributes.controls True, attribute "preload" "none", Html.Events.on "error" (D.succeed (VideoFailed True)) ]
            []
        , Html.form [ attribute "method" "dialog" ] [ button [ class "pill" ] [ text "Close" ] ]
        , if failed then
            p [ attribute "role" "alert" ] [ text "This video couldn’t play here. Try saving the file and opening it in another player." ]

          else
            text ""
        ]


view : Model -> Html Msg
view model =
    let
        pill : Format -> String -> Html Msg
        pill format label =
            button
                [ class
                    (if model.format == format then
                        "pill active"

                     else
                        "pill"
                    )
                , attribute "aria-pressed"
                    (if model.format == format then
                        "true"

                     else
                        "false"
                    )
                , attribute "data-format" (Media.formatName format)
                , onClick (Select format)
                ]
                [ text label ]
    in
    div [ class "workspace" ]
        [ div [ class "input-section" ]
            [ textarea [ id "urls", attribute "aria-label" "Media URLs", placeholder "Paste one or more URLs...", rows 2, value model.draft, onInput Edit, preventDefaultOn "keydown" enter ] []
            , p [ class "hint" ] [ text "Separate links with spaces, commas or newlines. Enter fetches. Shift+Enter adds a line." ]
            , div [ class "controls" ]
                [ div [ class "pill-group" ] [ pill Video "Video", pill Audio "Audio" ]
                , button [ class "fetch-btn", id "goBtn", disabled (model.fetch /= Idle), onClick Fetch ]
                    [ text
                        (if model.fetch == Idle then
                            "Fetch"

                         else
                            "Fetching…"
                        )
                    ]
                , if model.fetch /= Idle then
                    button [ class "pill", onClick Stop ] [ text "Stop" ]

                  else
                    text ""
                , button [ class "pill", onClick Reset ] [ text "Reset" ]
                ]
            , p [ class "hint" ] [ text "Transcription, text actions and speech use the models configured on your server." ]
            , div [ attribute "role" "alert", class "errors" ]
                [ text model.error
                , text
                    (if model.registry.warning == "" then
                        ""

                     else
                        "\nactions.json · " ++ model.registry.warning
                    )
                ]
            , Html.map Configure (Settings.view model.settings)
            , Html.Lazy.lazy3 updateStatus model.updates model.fetch model.cards
            ]
        , Html.Lazy.lazy7 results model.format model.registry.actions model.library model.now (Settings.platform model.settings) model.cards model.order
        , Html.Lazy.lazy player model.videoFailed
        ]
