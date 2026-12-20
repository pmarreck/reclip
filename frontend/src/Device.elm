port module Device exposing (Reply(..), copy, decode, events, listen, modal, release, reload, save)

import Api
import Job
import Json.Decode as D exposing (Decoder, field, string)
import Json.Encode as E
import Media


port device : E.Value -> Cmd msg


port events : (D.Value -> msg) -> Sub msg


type Reply
    = Copied Bool
    | Heard (Result Api.Problem Job.Progress)
    | Saved (Result Api.Problem ())


decode : Decoder ( Int, String, ( Int, Reply ) )
decode =
    D.map4 (\card key serial reply -> ( card, key, ( serial, reply ) ))
        (field "card" D.int)
        (field "key" string)
        (field "serial" D.int)
        (field "tag" string |> D.andThen replyDecoder)


replyDecoder : String -> Decoder Reply
replyDecoder tag =
    case tag of
        "copy" ->
            D.map Copied (field "ok" D.bool)

        "listen" ->
            Api.json (D.oneOf [ D.map Job.Queued (field "job_id" string), D.map2 (\url mime -> Job.Finished (Job.Sound url (Media.label "" mime))) (field "audio" string) (field "mime" string) ])
                |> D.map Heard

        "save" ->
            Api.json Api.ok |> D.map Saved

        _ ->
            D.fail "Unknown device reply"


send : String -> Int -> String -> Int -> List ( String, E.Value ) -> Cmd msg
send tag card key serial fields =
    device (E.object ([ ( "tag", E.string tag ), ( "card", E.int card ), ( "key", E.string key ), ( "serial", E.int serial ) ] ++ fields))


copy : Int -> String -> Int -> String -> Cmd msg
copy card key serial body =
    send "copy" card key serial [ ( "text", E.string body ) ]


listen : Int -> String -> Int -> String -> String -> Cmd msg
listen card key serial url source =
    send "listen" card key serial [ ( "body", E.object [ ( "url", E.string url ), ( "source", E.string source ) ] ) ]


save : Int -> String -> Int -> String -> String -> Cmd msg
save card key serial url source =
    send "save" card key serial [ ( "body", E.object [ ( "url", E.string url ), ( "source", E.string source ), ( "format", E.string "original" ) ] ) ]


modal : Bool -> Cmd msg
modal opened =
    device (E.object [ ( "tag", E.string "modal" ), ( "opened", E.bool opened ) ])


reload : Cmd msg
reload =
    device (E.object [ ( "tag", E.string "reload" ) ])


release : Job.Status -> Cmd msg
release state =
    case state of
        Job.Complete (Job.Sound url _) ->
            device (E.object [ ( "tag", E.string "release" ), ( "url", E.string url ) ])

        _ ->
            Cmd.none
