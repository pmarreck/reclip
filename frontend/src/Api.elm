module Api exposing (Problem(..), defaultString, explain, flag, get, json, later, ok, post, request, valueOr)

import DecodeField
import Http
import Json.Decode as D exposing (Decoder)
import Json.Encode as E
import Process
import Task


type Problem
    = Transport
    | Rejected Int String
    | Invalid D.Error
    | Failure String


explain : Problem -> String
explain problem =
    case problem of
        Transport ->
            "Lost connection. Check the server and try again."

        Invalid error ->
            "Unexpected server response. " ++ String.left 180 (D.errorToString error)

        Failure reason ->
            friendly reason

        Rejected code reason ->
            if reason == "" then
                "HTTP " ++ String.fromInt code

            else
                friendly reason


friendly : String -> String
friendly reason =
    if String.contains "Gallery authentication required:" reason then
        String.lines reason |> List.head |> Maybe.withDefault reason

    else
        [ ( "Unsupported URL", "This URL is not supported" ), ( "Video unavailable", "Video is unavailable or private" ), ( "Private video", "This video is private" ), ( "HTTP Error 403", "Access denied by the platform" ), ( "HTTP Error 404", "Video not found" ), ( "copyright", "Video blocked due to copyright" ), ( "geo", "Video not available in your region" ), ( "timed out", "Request timed out. Try again." ), ( "network", "Network error. Check your connection." ) ]
            |> List.filter (\( key, _ ) -> String.contains (String.toLower key) (String.toLower reason))
            |> List.head
            |> Maybe.map Tuple.second
            |> Maybe.withDefault reason


later : Float -> msg -> Cmd msg
later ms msg =
    Process.sleep ms |> Task.perform (\_ -> msg)


get : String -> Decoder a -> (Result Problem a -> msg) -> Cmd msg
get path =
    request "GET" path Http.emptyBody


post : String -> List ( String, E.Value ) -> Decoder a -> (Result Problem a -> msg) -> Cmd msg
post path fields =
    request "POST" path (Http.jsonBody (E.object fields))


request : String -> String -> Http.Body -> Decoder a -> (Result Problem a -> msg) -> Cmd msg
request method path body decoder tag =
    Http.request { method = method, url = "/api/" ++ path, headers = [ Http.header "Cache-Control" "no-store" ], body = body, tracker = Nothing, timeout = Just 120000, expect = Http.expectStringResponse tag (parse decoder) }


parse : Decoder a -> Http.Response String -> Result Problem a
parse decoder response =
    case response of
        Http.GoodStatus_ _ raw ->
            D.decodeString (json decoder) raw |> Result.mapError Invalid |> Result.andThen identity

        Http.BadStatus_ meta raw ->
            Err (Rejected meta.statusCode (D.decodeString (D.field "error" D.string) raw |> Result.withDefault ""))

        _ ->
            Err Transport


json : Decoder a -> Decoder (Result Problem a)
json decoder =
    DecodeField.optionalNullable "error" D.string
        |> D.andThen
            (\err ->
                case err of
                    Nothing ->
                        D.map Ok decoder

                    Just problem ->
                        D.succeed (Err (Failure problem))
            )


ok : Decoder ()
ok =
    D.field "ok" D.bool
        |> D.andThen
            (\success ->
                if success then
                    D.succeed ()

                else
                    D.fail "Command rejected"
            )


flag : String -> Decoder Bool
flag key =
    valueOr False key D.bool


valueOr : a -> String -> Decoder a -> Decoder a
valueOr fallback key decoder =
    DecodeField.optionalNullable key decoder |> D.map (Maybe.withDefault fallback)


defaultString : String -> Decoder String
defaultString key =
    valueOr "" key D.string
