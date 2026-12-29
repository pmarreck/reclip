module Card exposing (Card, Msg(..), busy, download, init, ready, release, update, view)

import Actions
import Api
import Device
import Dict exposing (Dict)
import Html exposing (Html, a, audio, button, div, img, span, text)
import Html.Attributes exposing (alt, attribute, autoplay, class, controls, disabled, href, rel, src, target)
import Html.Events exposing (on, onClick)
import Html.Keyed
import Job exposing (Output(..), Status(..))
import Json.Decode as D
import Json.Encode as E
import Media exposing (Format(..), Media(..))
import Set exposing (Set)
import Url


type alias Card =
    { id : Int, url : String, media : Media, cache : Maybe Media.Cache, quality : Maybe String, serial : Int, jobs : Dict String Status, editor : Maybe Actions.Editor, params : Dict String String, expanded : Set String, feedback : Dict String ( Int, String ), failedPreviews : Set String }


type Msg
    = Pick String
    | Start String
    | Editor Actions.Msg
    | Work String Job.Msg
    | Expand String
    | Copy String String
    | Listen String String
    | Save String String
    | Reply String Int Device.Reply
    | Forget String Int
    | AudioFailed String String
    | PreviewFailed String


init : Int -> String -> Media -> Maybe Media.Cache -> Card
init id url media cache =
    let
        first : Maybe String
        first =
            case media of
                Movie clip ->
                    List.head clip.formats |> Maybe.map .id

                Gallery _ _ _ ->
                    Nothing
    in
    Card id url media cache first 0 Dict.empty Nothing Dict.empty Set.empty Dict.empty Set.empty


release : Card -> Cmd msg
release card =
    Dict.values card.jobs |> List.map Device.release |> Cmd.batch


download : String
download =
    "download"


busy : String -> Card -> Bool
busy key card =
    Dict.get key card.jobs |> Maybe.map Job.pending |> Maybe.withDefault False


ready : Card -> Bool
ready card =
    case card.media of
        Movie _ ->
            card.cache == Nothing && not (busy download card)

        Gallery _ _ _ ->
            False


start : Format -> Actions.Run -> Card -> ( Card, Cmd Msg )
start format run card =
    case card.media of
        Gallery _ _ _ ->
            ( card, Cmd.none )

        Movie clip ->
            let
                endpoint : String
                endpoint =
                    case run.key of
                        "download" ->
                            "download"

                        "speakers" ->
                            "diarize"

                        "transcribe" ->
                            "transcribe"

                        _ ->
                            "action/" ++ Url.percentEncode run.key

                fields : List ( String, E.Value )
                fields =
                    case endpoint of
                        "download" ->
                            Media.downloadFields format card.cache card.quality clip

                        "transcribe" ->
                            [ ( "title", E.string clip.title ) ]

                        "diarize" ->
                            [ ( "title", E.string clip.title ) ]

                        _ ->
                            [ ( "params", E.dict identity E.string run.params ) ]

                ( job, cmd ) =
                    Job.start card.serial endpoint (( "url", E.string card.url ) :: (fields ++ run.extra)) (Job.source run.key run.params)

                speech : String
                speech =
                    "speech:" ++ run.key
            in
            ( { card | jobs = Dict.insert run.key job (Dict.remove speech card.jobs), feedback = Dict.remove run.key (Dict.remove speech card.feedback), expanded = Set.remove run.key card.expanded }
            , Cmd.batch [ Cmd.map (Work run.key) cmd, Device.release (Maybe.withDefault Canceled (Dict.get speech card.jobs)) ]
            )


update : Format -> Msg -> Card -> ( Card, Cmd Msg )
update format msg previous =
    let
        card : Card
        card =
            { previous | serial = previous.serial + 1 }

        feedback : String -> Int -> String -> Cmd Msg -> ( Card, Cmd Msg )
        feedback key token label cmd =
            ( { card | feedback = Dict.insert key ( token, label ) card.feedback }, cmd )

        work : String -> Job.Msg -> ( Card, Cmd Msg )
        work key m =
            let
                ( next, cmd ) =
                    Job.update key m (Dict.get key card.jobs |> Maybe.withDefault Canceled)
            in
            ( { card | jobs = Dict.insert key next card.jobs }, Cmd.map (Work key) cmd )
    in
    case msg of
        Start key ->
            start format (Actions.Run key Dict.empty []) card

        Pick quality ->
            ( { card | quality = Just quality, jobs = Dict.remove download card.jobs }, Cmd.none )

        Editor event ->
            let
                ( next, cmd, run ) =
                    Actions.update card.serial event card
            in
            case run of
                Just action ->
                    start format action next

                Nothing ->
                    ( next, Cmd.map Editor cmd )

        Work key event ->
            work key event

        Expand key ->
            ( { card
                | expanded =
                    (if Set.member key card.expanded then
                        Set.remove

                     else
                        Set.insert
                    )
                        key
                        card.expanded
              }
            , Cmd.none
            )

        Copy key body ->
            feedback key card.serial "Copying…" (Device.copy card.id key card.serial body)

        Listen key source ->
            ( { card | jobs = Dict.insert ("speech:" ++ key) (Starting card.serial) card.jobs }, Device.listen card.id key card.serial card.url source )

        Save key source ->
            feedback ("speech:" ++ key) card.serial "Saving…" (Device.save card.id key card.serial card.url source)

        Reply key serial (Device.Heard result) ->
            if Dict.get ("speech:" ++ key) card.jobs == Just (Starting serial) then
                work ("speech:" ++ key) (Job.Received serial result)

            else
                ( card, discard result )

        Reply key serial (Device.Saved result) ->
            let
                name : String
                name =
                    "speech:" ++ key
            in
            if current card name serial then
                case result of
                    Err problem ->
                        feedback name serial (Api.explain problem) Cmd.none

                    Ok () ->
                        update format (Forget name serial) card

            else
                ( card, Cmd.none )

        Reply key serial (Device.Copied success) ->
            if current card key serial then
                feedback key
                    serial
                    (if success then
                        "Copied!"

                     else
                        "Copy failed"
                    )
                    (Api.later 1500 (Forget key serial))

            else
                ( card, Cmd.none )

        Forget key serial ->
            if current card key serial then
                ( { card | feedback = Dict.remove key card.feedback }, Cmd.none )

            else
                ( card, Cmd.none )

        PreviewFailed source ->
            ( { card | failedPreviews = Set.insert source card.failedPreviews }, Cmd.none )

        AudioFailed key url ->
            case Dict.get key card.jobs of
                Just (Complete (Sound actual file)) ->
                    if url == actual then
                        ( { card | jobs = Dict.insert key (Failed (Api.Failure "Audio could not be played")) card.jobs }, Device.release (Complete (Sound actual file)) )

                    else
                        ( card, Cmd.none )

                _ ->
                    ( card, Cmd.none )


current : Card -> String -> Int -> Bool
current card key serial =
    Maybe.map Tuple.first (Dict.get key card.feedback) == Just serial


discard : Result Api.Problem Job.Progress -> Cmd msg
discard result =
    case result of
        Ok (Job.Finished output) ->
            Device.release (Complete output)

        _ ->
            Cmd.none


btn : String -> Msg -> Html Msg
btn label msg =
    button [ class "card-dl-btn card-btn-alt", onClick msg ] [ text label ]


status : String -> String -> Status -> Html Msg
status key name state =
    case state of
        Failed problem ->
            span [ class "card-status error", attribute "role" "alert" ] [ text (name ++ " · " ++ Api.explain problem) ]

        Canceled ->
            span [ class "card-status" ] [ text (name ++ " · Stopped watching. Server work may continue.") ]

        _ ->
            span [ class "card-status downloading" ] [ text (name ++ "… "), btn "Stop watching" (Work key Job.Cancel) ]


speechView : Card -> String -> String -> Html Msg
speechView card key source =
    let
        name : String
        name =
            "speech:" ++ key

        listen : Html Msg
        listen =
            btn "Listen" (Listen key source)
    in
    case Dict.get name card.jobs of
        Nothing ->
            listen

        Just (Complete (Sound url file)) ->
            div [ class "player" ]
                [ audio [ controls True, autoplay True, src url, on "error" (D.succeed (AudioFailed name url)) ] []
                , btn (Media.label file "audio/wav") (Save key source)
                , text (feedbackLabel card name "")
                ]

        Just state ->
            div []
                [ status name "Speech" state
                , if Job.pending state then
                    text ""

                  else
                    listen
                ]


feedbackLabel : Card -> String -> String -> String
feedbackLabel card key fallback =
    Dict.get key card.feedback |> Maybe.map Tuple.second |> Maybe.withDefault fallback


resultView : Card -> ( String, String ) -> ( String, Html Msg )
resultView card ( key, name ) =
    ( key
    , case Dict.get key card.jobs of
        Nothing ->
            text ""

        Just (Complete (Written body filename source)) ->
            let
                expanded : Bool
                expanded =
                    Set.member key card.expanded
            in
            div [ class "op-result" ]
                [ div [ class "op-result-header" ]
                    [ span [ class "op-result-label" ]
                        [ text
                            (name
                                ++ (if String.contains "-diarized" filename then
                                        " (diarized)"

                                    else
                                        ""
                                   )
                            )
                        ]
                    , div [ class "card-actions" ]
                        [ speechView card key source
                        , button [ class "card-dl-btn done copy-btn", attribute "data-op" key, onClick (Copy key body) ] [ text (feedbackLabel card key "Copy") ]
                        , if String.length body > 500 then
                            btn
                                (if expanded then
                                    "Collapse"

                                 else
                                    "Expand"
                                )
                                (Expand key)

                          else
                            text ""
                        , a
                            [ class "card-dl-btn done"
                            , href ("data:text/plain;charset=utf-8," ++ Url.percentEncode body)
                            , Html.Attributes.download
                                (if filename == "" then
                                    key ++ ".txt"

                                 else
                                    filename
                                )
                            ]
                            [ text "Save" ]
                        ]
                    ]
                , div
                    [ class
                        (if expanded then
                            "op-result-text expanded"

                         else
                            "op-result-text"
                        )
                    ]
                    [ text body ]
                ]

        Just state ->
            status key name state
    )


downloadView : Card -> Format -> Html Msg
downloadView card format =
    let
        suffix : String -> String
        suffix file =
            if file == "" then
                ""

            else
                " " ++ Media.label file ""
    in
    case Dict.get download card.jobs of
        Just (Complete (File job file _)) ->
            div [] [ a [ class "card-dl-btn done", href ("/api/file/" ++ Url.percentEncode job), Html.Attributes.download file ] [ text ("Save" ++ suffix file) ], text (" " ++ file) ]

        Just state ->
            div []
                [ status download "Download" state
                , if Job.pending state then
                    text ""

                  else
                    btn "Retry" (Start download)
                ]

        Nothing ->
            button [ class "card-dl-btn", onClick (Start download) ]
                [ text
                    ("Download"
                        ++ (case card.cache of
                                Nothing ->
                                    ""

                                Just cache ->
                                    suffix
                                        (if format == Audio then
                                            cache.audioType

                                         else
                                            cache.videoType
                                        )
                           )
                    )
                ]


videoHash : Card -> Maybe String
videoHash card =
    case Dict.get download card.jobs of
        Just (Complete (File _ _ (Just hash))) ->
            Just hash

        _ ->
            card.cache
                |> Maybe.andThen
                    (\cache ->
                        if cache.video then
                            Just cache.hash

                        else
                            Nothing
                    )


preview : Card -> String -> String -> Html Msg
preview card title thumbnail =
    let
        poster : List String -> Html Msg
        poster sources =
            case List.filter (\url -> url /= "" && not (Set.member url card.failedPreviews)) sources of
                source :: _ ->
                    img [ src source, alt "", attribute "loading" "lazy", attribute "referrerpolicy" "no-referrer", on "error" (D.succeed (PreviewFailed source)) ] []

                [] ->
                    text ""
    in
    case videoHash card of
        Just hash ->
            let
                base : String
                base =
                    "/api/cache/entry/" ++ Url.percentEncode hash
            in
            button
                [ class "card-thumb"
                , attribute "aria-label"
                    ("Play fullscreen · "
                        ++ (if title == "" then
                                card.url

                            else
                                title
                           )
                    )
                , attribute "data-playback" (base ++ "/video")
                ]
                [ poster [ thumbnail, base ++ "/preview" ] ]

        Nothing ->
            div [ class "card-thumb" ] [ poster [ thumbnail ] ]


view : Format -> List Actions.Action -> Card -> Html Msg
view chosen actions card =
    case card.media of
        Gallery hash photos count ->
            div [ class "card-body" ]
                [ div [ class "card-meta" ] [ text card.url, text (" · " ++ String.fromInt (max count (List.length photos)) ++ " images") ]
                , if List.isEmpty photos then
                    text "Metadata only. Download All to fetch images."

                  else
                    text "Long-press or right-click to save individual images."
                , div [ class "image-grid" ] (List.map (\photo -> a [ href photo.url, target "_blank", rel "noopener noreferrer" ] [ img [ src photo.url, alt photo.filename, attribute "loading" "lazy" ] [] ]) photos)
                , a [ class "card-dl-btn", href ("/api/download-all/" ++ Url.percentEncode hash), attribute "download" "" ] [ text "Download All (zip)" ]
                ]

        Movie clip ->
            let
                format : Format
                format =
                    Media.pref chosen card.cache

                duration : Int
                duration =
                    floor clip.duration

                chip : { id : String, label : String } -> Html Msg
                chip q =
                    button
                        [ class
                            (if Just q.id == card.quality then
                                "q-chip active"

                             else
                                "q-chip"
                            )
                        , disabled (busy download card)
                        , onClick (Pick q.id)
                        ]
                        [ text q.label ]
            in
            div [ class "media" ]
                [ preview card clip.title clip.thumbnail
                , div [ class "card-body" ]
                    [ div [ class "card-title" ]
                        [ text
                            (if clip.title == "" then
                                card.url

                             else
                                clip.title
                            )
                        ]
                    , div [ class "card-meta" ]
                        [ text clip.uploader
                        , if duration > 0 then
                            text (" · " ++ String.fromInt (duration // 60) ++ ":" ++ String.padLeft 2 '0' (String.fromInt (modBy 60 duration)))

                          else
                            text ""
                        ]
                    , div [ class "card-actions" ]
                        ([ downloadView card format, button [ class "card-dl-btn card-btn-alt", disabled (busy "transcribe" card), onClick (Start "transcribe") ] [ text "Transcribe" ] ]
                            ++ List.map (Html.map Editor) (Actions.buttons (\key -> busy key card) actions)
                            ++ (if format == Video && List.length clip.formats > 1 then
                                    List.map chip clip.formats

                                else
                                    []
                               )
                        )
                    , Html.map Editor (Actions.view card)
                    , Html.Keyed.node "div"
                        [ class "card-ops", attribute "aria-live" "polite" ]
                        (List.map (resultView card) ([ ( "transcribe", "Transcribe" ), ( "speakers", "Diarize" ) ] ++ List.map (\a -> ( a.key, a.name )) actions))
                    ]
                ]
