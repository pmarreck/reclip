port module Landing exposing (main)

import Browser
import Html exposing (a, text)
import Html.Attributes exposing (href)
import Json.Decode as D


port redirect : String -> Cmd msg


destination : D.Decoder String
destination =
    D.map2 (\query fragment -> "README.html" ++ query ++ fragment)
        (D.field "query" D.string)
        (D.field "fragment" D.string)


init : D.Value -> ( String, Cmd Never )
init flags =
    case D.decodeValue destination flags of
        Ok target ->
            ( target, redirect target )

        Err _ ->
            ( "README.html", Cmd.none )


main : Program D.Value String Never
main =
    Browser.element
        { init = init
        , update = never
        , subscriptions = always Sub.none
        , view = \target -> a [ href target ] [ text "Open the ReClip walkthrough" ]
        }
