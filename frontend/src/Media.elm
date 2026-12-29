module Media exposing (Cache, Clip, Format(..), Media(..), Photo, Quality, age, cacheDecoder, decoder, downloadFields, fmtSize, formatName, label, playlistDecoder, pref, urls)

import Api exposing (defaultString, flag, valueOr)
import Json.Decode as D exposing (Decoder, field, string)
import Json.Encode as E
import Set
import Url


type Format
    = Audio
    | Video


type alias Cache =
    { hash : String, pinned : Bool, size : Float, access : Float, audio : Bool, video : Bool, audioType : String, videoType : String }


type alias Clip =
    { title : String, thumbnail : String, duration : Float, uploader : String, formats : List Quality }


type alias Quality =
    { id : String, label : String }


type alias Photo =
    { url : String, filename : String }


type Media
    = Movie Clip
    | Gallery String (List Photo) Int



-- @big_o {"function":"Media.urls","id":"parse_urls","n":"input characters","work":"characters scanned and compared","model":"O(n log n)"}


urls : String -> Result String (List String)
urls raw =
    let
        entries : List String
        entries =
            String.replace "," " " raw |> String.words

        unique : String -> ( Set.Set String, List String ) -> ( Set.Set String, List String )
        unique item ( seen, acc ) =
            if Set.member item seen then
                ( seen, acc )

            else
                ( Set.insert item seen, item :: acc )
    in
    if List.isEmpty entries || List.any (\s -> Url.fromString s == Nothing) entries then
        Err "Enter complete http:// or https:// links separated by spaces, commas or newlines."

    else
        Ok (List.foldl unique ( Set.empty, [] ) entries |> Tuple.second |> List.reverse)


pref : Format -> Maybe Cache -> Format
pref chosen cache =
    case cache of
        Nothing ->
            chosen

        Just c ->
            case ( c.audio, c.video ) of
                ( True, False ) ->
                    Audio

                ( False, True ) ->
                    Video

                _ ->
                    chosen


formatName : Format -> String
formatName format =
    case format of
        Audio ->
            "audio"

        Video ->
            "video"


downloadFields : Format -> Maybe Cache -> Maybe String -> Clip -> List ( String, E.Value )
downloadFields chosen cached quality clip =
    [ ( "title", E.string clip.title )
    , ( "thumbnail", E.string clip.thumbnail )
    , ( "format", E.string (formatName (pref chosen cached)) )
    , ( "format_id", Maybe.map E.string quality |> Maybe.withDefault E.null )
    ]


label : String -> String -> String
label name mime =
    let
        ext : String
        ext =
            String.split "." name |> List.reverse |> List.head |> Maybe.withDefault ""
    in
    if String.length ext >= 2 && String.length ext <= 5 && String.all Char.isAlphaNum ext then
        String.toUpper ext

    else
        case String.split ";" mime |> List.head |> Maybe.withDefault "" |> String.trim |> String.toLower of
            "audio/wav" ->
                "WAV"

            "audio/x-wav" ->
                "WAV"

            "audio/ogg" ->
                "OGG"

            "audio/webm" ->
                "WEBM"

            "video/webm" ->
                "WEBM"

            "audio/mp4" ->
                "M4A"

            "video/mp4" ->
                "MP4"

            "audio/mpeg" ->
                "MP3"

            "audio/flac" ->
                "FLAC"

            "audio/opus" ->
                "OPUS"

            _ ->
                ""


decoder : Decoder Media
decoder =
    valueOr "video" "kind" string
        |> D.andThen
            (\kind ->
                case kind of
                    "images" ->
                        D.map3 Gallery (field "entry_hash" string) photos (valueOr 0 "item_count" D.int)

                    "video" ->
                        D.map5 Clip
                            (field "title" (D.nullable string) |> D.map (Maybe.withDefault ""))
                            (defaultString "thumbnail")
                            (valueOr 0 "duration" D.float)
                            (defaultString "uploader")
                            (valueOr [] "formats" (D.list (D.map2 Quality (field "id" string) (field "label" string))))
                            |> D.map Movie

                    _ ->
                        D.fail "Unknown media type"
            )


photos : Decoder (List Photo)
photos =
    D.oneOf [ field "items" D.value |> D.map (always True), D.succeed False ]
        |> D.andThen
            (\fresh ->
                if fresh then
                    field "items" (D.list (D.map2 Photo (field "url" string) (field "filename" string)))

                else
                    D.map2 (\hash files -> List.map (\name -> Photo ("/media/" ++ Url.percentEncode hash ++ "/" ++ Url.percentEncode name) name) files) (field "entry_hash" string) (field "media_files" (D.list string))
            )


cacheDecoder : Decoder (List ( String, Media, Cache ))
cacheDecoder =
    field "entries"
        (D.list
            (D.map3 (\url media cache -> ( url, media, cache ))
                (field "url" string)
                decoder
                (D.map8 Cache
                    (field "entry_hash" string)
                    (flag "pinned")
                    (valueOr 0 "size_mb" D.float)
                    (valueOr 0 "last_accessed" D.float)
                    (flag "has_audio")
                    (flag "has_video")
                    (defaultString "audio_format")
                    (defaultString "video_format")
                )
            )
        )


playlistDecoder : Decoder (List ( String, Media ))
playlistDecoder =
    field "entries" (D.list (D.map2 Tuple.pair (field "url" string) decoder))


fmtSize : Float -> String
fmtSize mb =
    if mb >= 1024 then
        String.fromFloat (toFloat (round (10 * mb / 1024)) / 10) ++ " GB"

    else if mb >= 1 then
        String.fromFloat (toFloat (round (10 * mb)) / 10) ++ " MB"

    else
        String.fromInt (round (mb * 1024)) ++ " KB"


age : Float -> Float -> String
age now timestamp =
    if timestamp == 0 || now == 0 then
        ""

    else
        relativeAge (now - timestamp)


relativeAge : Float -> String
relativeAge diff =
    if diff < 60 then
        "just now"

    else if diff < 3600 then
        String.fromInt (round (diff / 60)) ++ "m ago"

    else if diff < 86400 then
        String.fromInt (round (diff / 3600)) ++ "h ago"

    else
        String.fromInt (round (diff / 86400)) ++ "d ago"
