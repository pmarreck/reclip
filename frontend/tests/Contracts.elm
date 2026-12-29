module Contracts exposing (suite)

import Api
import Dict
import Expect
import Job exposing (Msg(..), Progress(..), Status(..))
import Json.Decode as D
import Media
import Test exposing (Test, describe, test)


suite : Test
suite =
    describe "Browser contracts"
        [ test "speaker output uses the server speech token" <|
            \_ ->
                D.decodeString (Job.decodeStatus "speakers" "x") """{"status":"done","text":"Mira","filename":"transcript_diarized.txt"}""" |> Expect.equal (Ok (Finished (Job.Written "Mira" "transcript_diarized.txt" "diarized")))
        , test "native labels and MIME fallback" <|
            \_ ->
                [ ( "interview.ogg", "", "OGG" ), ( "clip.webm", "", "WEBM" ), ( "voice.opus", "", "OPUS" ), ( "recording.m4a", "", "M4A" ), ( "legacy.mp3", "", "MP3" ), ( "video.mkv", "", "MKV" ), ( "", "audio/wav", "WAV" ), ( "", "audio/ogg; codecs=opus", "OGG" ), ( "", "audio/webm", "WEBM" ), ( "", "audio/mp4", "M4A" ), ( "", "", "" ), ( "<script>", "", "" ) ]
                    |> List.map (\( file, mime, expected ) -> Media.label file mime == expected)
                    |> Expect.equal (List.repeat 12 True)
        , test "temporary connection errors recover and reset the counter" <|
            \_ ->
                drive [ Received 2 (Err Api.Transport), Received 2 (Ok Working) ] |> Expect.equal (Polling 2 "clip" 0)
        , test "three failures stop polling" <|
            \_ ->
                drive (List.repeat 3 (Received 2 (Err Api.Transport)) ++ [ Tick 2, Received 2 (Ok Working) ]) |> Expect.equal (Failed Api.Transport)
        , test "late jobs and canceled work cannot replace a result" <|
            \_ ->
                drive [ Cancel, Received 2 done, Tick 2 ] |> Expect.equal Canceled
        , test "old request ID ignored" <| \_ -> drive [ Received 1 done ] |> Expect.equal (Polling 2 "clip" 0)
        , test "done stays terminal" <|
            \_ ->
                drive [ Received 2 done, Tick 2, Received 2 (Err Api.Transport) ] |> Expect.equal (Complete (Job.File "clip" "clip.webm" Nothing))
        , test "malformed formats fail even though optional" <|
            \_ ->
                D.decodeString Media.decoder """{"title":"Night","formats":[{"label":true}]}""" |> Expect.err
        , test "optional null and missing fields" <|
            \_ ->
                D.decodeString Media.decoder """{"title":"Night","duration":null}""" |> Expect.ok
        , test "malformed status cannot succeed" <|
            \_ ->
                D.decodeString (Job.decodeStatus "download" "42") """{"status":"done","filename":null}""" |> Expect.err
        , test "gallery authentication detail wins over HTTP 403" <|
            \_ ->
                Api.explain (Api.Failure "Gallery authentication required: sign in\nHTTP Error 403") |> Expect.equal "Gallery authentication required: sign in"
        , test "translation source when uncached" <|
            \_ ->
                Job.source "translate" (Dict.singleton "language" "New Language") |> Expect.equal "summary-new-language"
        , test "server filename wins for cached prompts" <|
            \_ ->
                D.decodeString (Job.cached "summary") """{"cached":true,"filename":"summary-diarized.txt","text":"Hi"}""" |> Expect.equal (Ok (Finished (Job.Written "Hi" "summary-diarized.txt" "summary-diarized")))
        ]


done : Result Api.Problem Progress
done =
    Ok (Finished (Job.File "clip" "clip.webm" Nothing))


drive : List Msg -> Status
drive =
    List.foldl (\msg state -> Job.update "download" msg state |> Tuple.first) (Polling 2 "clip" 0)
