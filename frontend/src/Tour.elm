port module Tour exposing (Guide, Model, Msg, Slide, main)

import Browser
import Html exposing (Html, a, article, blockquote, button, div, figcaption, figure, h2, img, nav, node, p, section, span, text)
import Html.Attributes exposing (alt, attribute, class, download, hidden, href, id, lang, src)
import Html.Events exposing (on, onClick)
import Json.Decode as D exposing (Decoder, field, string)
import Json.Encode as E


port locationChanged : (D.Value -> msg) -> Sub msg


port present : E.Value -> Cmd msg


type alias Slide =
    { key : String, label : String, heading : String, hint : String, sample : String, image : String, caption : String, file : Maybe String }


type alias Guide =
    { episode : String, title : String, slides : List Slide, current : Slide, enlarged : Bool }


type Msg
    = Navigate D.Value
    | Enlarge
    | Close
    | Reset


slideDecoder : Decoder Slide
slideDecoder =
    D.map8 Slide
        (field "key" string)
        (field "label" string)
        (field "heading" string)
        (field "hint" string)
        (field "sample" string)
        (field "image" string)
        (field "caption" string)
        (field "file" (D.nullable string))


guideDecoder : Decoder Guide
guideDecoder =
    D.map4 (\episode title slides hash -> ( episode, title, ( slides, hash ) ))
        (field "episode" string)
        (field "title" string)
        (field "slides" (D.list slideDecoder))
        (field "hash" string)
        |> D.andThen
            (\( episode, title, ( slides, hash ) ) ->
                case slides of
                    [] ->
                        D.fail "Missing walkthrough steps"

                    first :: _ ->
                        D.succeed (Guide episode title slides (selected hash slides first) False)
            )



-- @big_o {"function":"Tour.selected","id":"show_step","n":"steps","work":"anchor comparisons","model":"O(n)"}


selected : String -> List Slide -> Slide -> Slide
selected hash slides first =
    List.filter (\s -> "#" ++ s.key == hash) slides |> List.head |> Maybe.withDefault first


type alias Model =
    Result D.Error Guide


show : Bool -> Model -> ( Model, Cmd Msg )
show reset model =
    case model of
        Err _ ->
            ( model, Cmd.none )

        Ok guide ->
            ( model
            , present
                (E.object
                    [ ( "title", E.string (guide.current.heading ++ " · " ++ guide.title) )
                    , ( "modal", E.bool guide.enlarged )
                    , ( "fragment"
                      , E.string
                            (if reset then
                                "#" ++ guide.current.key

                             else
                                ""
                            )
                      )
                    ]
                )
            )


update : Msg -> Model -> ( Model, Cmd Msg )
update msg model =
    case model of
        Err _ ->
            ( model, Cmd.none )

        Ok guide ->
            case msg of
                Navigate raw ->
                    D.decodeValue string raw
                        |> Result.map (\hash -> { guide | current = selected hash guide.slides (Maybe.withDefault guide.current (List.head guide.slides)), enlarged = False })
                        |> show False

                Enlarge ->
                    show False (Ok { guide | enlarged = True })

                Close ->
                    show False (Ok { guide | enlarged = False })

                Reset ->
                    show True (Ok { guide | current = Maybe.withDefault guide.current (List.head guide.slides), enlarged = False })


step : Slide -> Int -> Slide -> Html Msg
step current index slide =
    a
        (href ("#" ++ slide.key)
            :: (if current.key == slide.key then
                    [ attribute "aria-current" "step" ]

                else
                    []
               )
        )
        [ span [] [ text (String.padLeft 2 '0' (String.fromInt (index + 1))) ], text (" " ++ slide.label) ]


card : Slide -> Slide -> Html Msg
card current slide =
    article [ id slide.key, hidden (slide.key /= current.key), attribute "aria-label" slide.label ]
        [ div []
            [ h2 [] [ text slide.heading ]
            , p [] [ text slide.hint ]
            , blockquote
                [ lang
                    (if slide.key == "translate" then
                        "es"

                     else
                        "en"
                    )
                ]
                [ text slide.sample ]
            , case slide.file of
                Nothing ->
                    p [] [ text "Fictional URL for this example" ]

                Just url ->
                    a [ class "save", download ("night-sky-" ++ slide.key ++ ".txt"), href url ] [ text "Save sample text ↓" ]
            ]
        , figure []
            [ button [ class "photo", onClick Enlarge ] [ screenshot slide ]
            , figcaption [ class "row" ] [ text slide.caption, button [ class "zoom", onClick Enlarge ] [ text "Enlarge ↗" ] ]
            ]
        ]


screenshot : Slide -> Html Msg
screenshot slide =
    img [ src slide.image, alt ("ReClip web app after " ++ slide.label) ] []


view : Model -> Html Msg
view model =
    case model of
        Err err ->
            p [ attribute "role" "alert" ] [ text ("Could not open the walkthrough. " ++ D.errorToString err) ]

        Ok guide ->
            section [ id "tour", class "enhanced", attribute "aria-label" "Screenshot walkthrough" ]
                [ div [ class "row" ] [ span [ class "label" ] [ text guide.episode ], button [ class "reset", onClick Reset ] [ text "Reset" ] ]
                , nav [ class "steps", attribute "aria-label" "Choose a step" ] (List.indexedMap (step guide.current) guide.slides)
                , div [ attribute "aria-live" "polite" ] (List.map (card guide.current) guide.slides)
                , node "dialog"
                    [ attribute "aria-label" "Enlarged screenshot", on "close" (D.succeed Close) ]
                    [ button [ onClick Close ] [ text "Close ×" ], screenshot guide.current ]
                ]


main : Program D.Value Model Msg
main =
    Browser.element { init = D.decodeValue guideDecoder >> show False, view = view, update = update, subscriptions = always (locationChanged Navigate) }
