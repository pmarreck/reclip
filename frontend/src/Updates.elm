module Updates exposing (Msg, State, init, subscriptions, update, view)

import Api
import Browser.Events as Events exposing (Visibility(..))
import Device
import Html exposing (Html, button, div, span, text)
import Html.Attributes exposing (attribute, class, disabled)
import Html.Events exposing (onClick)
import Json.Decode as D
import Time


type State
    = State String Visibility Status


type Status
    = Quiet
    | Checking Bool
    | Current
    | Available
    | Unreachable


type Msg
    = Check
    | Tick
    | VisibilityChanged Visibility
    | Checked (Result Api.Problem String)
    | Reload


init : D.Value -> ( State, Cmd Msg )
init flags =
    ( State (D.decodeValue D.string flags |> Result.withDefault "") Visible (Checking False), check )


check : Cmd Msg
check =
    Api.get "version" (D.field "version" D.string) Checked


subscriptions : State -> Sub Msg
subscriptions (State _ visibility _) =
    Sub.batch
        [ Events.onVisibilityChange VisibilityChanged
        , if visibility == Visible then
            Time.every (15 * 60 * 1000) (always Tick)

          else
            Sub.none
        ]


update : Bool -> Msg -> State -> ( State, Cmd Msg )
update busy msg ((State version visibility status) as state) =
    let
        start : Bool -> Visibility -> ( State, Cmd Msg )
        start manual next =
            case status of
                Checking requested ->
                    ( State version next (Checking (manual || requested)), Cmd.none )

                Available ->
                    ( State version next Available, Cmd.none )

                _ ->
                    ( State version next (Checking manual), check )
    in
    case msg of
        Check ->
            start True visibility

        VisibilityChanged Hidden ->
            ( State version Hidden status, Cmd.none )

        VisibilityChanged Visible ->
            start False Visible

        Tick ->
            start False visibility

        Checked result ->
            case result of
                Ok current ->
                    if String.isEmpty current || String.isEmpty version then
                        ( State version visibility Unreachable, Cmd.none )

                    else if version /= current then
                        ( State version visibility Available, Cmd.none )

                    else if status == Checking True then
                        ( State version visibility Current, Cmd.none )

                    else
                        ( State version visibility Quiet, Cmd.none )

                Err _ ->
                    ( State version visibility Unreachable, Cmd.none )

        Reload ->
            if status == Available && not busy then
                ( state, Device.reload )

            else
                ( state, Cmd.none )


view : Bool -> State -> Html Msg
view busy (State _ _ status) =
    let
        message : String
        message =
            case status of
                Quiet ->
                    ""

                Checking manual ->
                    if manual then
                        "Checking…"

                    else
                        ""

                Current ->
                    "ReClip+ is up to date."

                Unreachable ->
                    "Couldn’t check for updates. Check your connection and try again."

                Available ->
                    if busy then
                        "Update available. Reload when your jobs finish."

                    else
                        "Update available. Reloading clears unsaved edits."
    in
    div [ class "app-updates" ]
        [ if status == Available then
            button [ class "card-dl-btn", onClick Reload, disabled busy ] [ text "Reload to update" ]

          else
            button [ class "card-dl-btn card-btn-alt", onClick Check, disabled (status == Checking True) ] [ text "Check for updates" ]
        , span [ attribute "role" "status" ] [ text message ]
        ]
