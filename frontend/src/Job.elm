module Job exposing (Msg(..), Output(..), Progress(..), Status(..), cached, decodeStatus, pending, source, start, update)

import Api exposing (Problem(..))
import Dict exposing (Dict)
import Json.Decode as D exposing (Decoder, field, string)
import Json.Encode as E
import Url


type Output
    = File String String (Maybe String)
    | Written String String String
    | Sound String String


type Status
    = Starting Int
    | Polling Int String Int
    | Complete Output
    | Failed Problem
    | Canceled


type Progress
    = Queued String
    | Working
    | Finished Output


type Msg
    = Received Int (Result Problem Progress)
    | Tick Int
    | Cancel


pending : Status -> Bool
pending state =
    case state of
        Starting _ ->
            True

        Polling _ _ _ ->
            True

        _ ->
            False


start : Int -> String -> List ( String, E.Value ) -> String -> ( Status, Cmd Msg )
start serial endpoint fields fallback =
    ( Starting serial
    , Api.post endpoint
        fields
        (if endpoint == "download" then
            queued

         else
            cached fallback
        )
        (Received serial)
    )


queued : Decoder Progress
queued =
    field "job_id" string
        |> D.andThen
            (\job ->
                if String.isEmpty job then
                    D.fail "Missing job ID"

                else
                    D.succeed (Queued job)
            )


cached : String -> Decoder Progress
cached fallback =
    Api.flag "cached"
        |> D.andThen
            (\hit ->
                if hit then
                    written fallback

                else
                    queued
            )


written : String -> Decoder Progress
written fallback =
    D.map2
        (\body file ->
            Finished
                (Written body
                    file
                    (if file == "transcript_diarized.txt" then
                        "diarized"

                     else if String.endsWith ".txt" file then
                        String.dropRight 4 file

                     else
                        fallback
                    )
                )
        )
        (field "text" string)
        (Api.defaultString "filename")


source : String -> Dict String String -> String
source key params =
    let
        slug : String
        slug =
            Dict.values params |> List.map (String.trim >> String.toLower >> String.replace " " "-") |> List.filter (not << String.isEmpty) |> String.join "-"
    in
    case key of
        "transcribe" ->
            "transcript"

        "speakers" ->
            "diarized"

        "summarize" ->
            "summary"

        "counterargue" ->
            key

        "translate" ->
            "summary-" ++ slug

        "translate_transcript" ->
            "translation-" ++ slug

        _ ->
            "action-"
                ++ key
                ++ (if String.isEmpty slug then
                        ""

                    else
                        "-" ++ slug
                   )


decodeStatus : String -> String -> Decoder Progress
decodeStatus key job =
    field "status" string
        |> D.andThen
            (\status ->
                case status of
                    "done" ->
                        if key == "download" then
                            D.map2 (\file hash -> Finished (File job file hash))
                                (field "filename" string)
                                (D.maybe (field "video_hash" string))

                        else if String.startsWith "speech:" key then
                            D.map (\file -> Finished (Sound ("/api/file/" ++ Url.percentEncode job) file)) (field "filename" string)

                        else
                            written (source key Dict.empty)

                    "processing" ->
                        D.succeed Working

                    "downloading" ->
                        D.succeed Working

                    _ ->
                        D.fail ("Unexpected job status " ++ status)
            )


update : String -> Msg -> Status -> ( Status, Cmd Msg )
update key msg state =
    case ( msg, state ) of
        ( Cancel, _ ) ->
            ( Canceled, Cmd.none )

        ( Tick serial, Polling current job _ ) ->
            if serial == current then
                ( state, Api.get ("status/" ++ Url.percentEncode job) (decodeStatus key job) (Received serial) )

            else
                ( state, Cmd.none )

        ( Received serial result, Starting current ) ->
            if serial == current then
                case result of
                    Ok (Queued job) ->
                        update key (Tick serial) (Polling serial job 0)

                    Ok (Finished output) ->
                        ( Complete output, Cmd.none )

                    Ok Working ->
                        ( Failed (Failure "Missing job ID"), Cmd.none )

                    Err problem ->
                        ( Failed problem, Cmd.none )

            else
                ( state, Cmd.none )

        ( Received serial result, Polling current job failures ) ->
            if serial == current then
                case result of
                    Ok Working ->
                        ( Polling serial job 0, Api.later 1000 (Tick serial) )

                    Ok (Finished output) ->
                        ( Complete output, Cmd.none )

                    Ok (Queued _) ->
                        ( Failed (Failure "Unexpected job ID"), Cmd.none )

                    Err problem ->
                        if failures < 2 && temporary problem then
                            ( Polling serial job (failures + 1)
                            , Api.later
                                (if failures == 0 then
                                    2000

                                 else
                                    4000
                                )
                                (Tick serial)
                            )

                        else
                            ( Failed problem, Cmd.none )

            else
                ( state, Cmd.none )

        _ ->
            ( state, Cmd.none )


temporary : Problem -> Bool
temporary problem =
    case problem of
        Transport ->
            True

        Rejected _ _ ->
            True

        _ ->
            False
