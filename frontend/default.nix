# Offline, sandboxed production build of the web entry points with nixpkgs' Elm.
#
# elm-srcs.nix pins every package elm.json names. Regenerate it whenever
# elm.json changes (`elm2nix convert > elm-srcs.nix`). Evaluation fails if it is
# stale or if elm.json's "elm-version" differs from nixpkgs' compiler; see
# nix/elm-home.nix. checks.nix runs the formatter, tests and elm-review.
{ pkgs ? import <nixpkgs> { } }:
let
  elm = pkgs.elmPackages.elm;
  manifest = builtins.fromJSON (builtins.readFile ./elm.json);
  dependencies = manifest.dependencies.direct // manifest.dependencies.indirect;
in
pkgs.stdenvNoCC.mkDerivation {
  pname = "reclip-web";
  version = "0.1.0";
  src = pkgs.lib.fileset.toSource {
    root = ./.;
    fileset = pkgs.lib.fileset.unions [ ./elm.json ./src ];
  };
  nativeBuildInputs = [ elm pkgs.uglify-js ];
  buildPhase = import ./nix/elm-home.nix {
    inherit pkgs elm;
    projects = [{ elmJson = ./elm.json; sources = import ./elm-srcs.nix; }];
  } + ''
    export GHCRTS=-N2
    set -o pipefail
    # Ship the notices from exactly the runtime packages in elm.json.
    cat ${../LICENSE} > licenses.txt
    ${pkgs.lib.concatStringsSep "\n" (pkgs.lib.mapAttrsToList (name: version: ''
      printf '\n%s\n\n' '${name} ${version}' >> licenses.txt
      cat "$ELM_HOME/${elm.version}/packages/${name}/${version}/LICENSE" >> licenses.txt
    '') dependencies)}
    for entry in Main Tour Landing; do
      elm make "src/$entry.elm" --optimize --output=elm.js
      uglifyjs elm.js --compress "pure_funcs=[F2,F3,F4,F5,F6,F7,F8,F9,A2,A3,A4,A5,A6,A7,A8,A9],pure_getters,keep_fargs=false,unsafe_comps,unsafe" \
        | uglifyjs --mangle --output "$entry.js"
    done
  '';
  installPhase = ''
    mkdir -p $out
    cp Main.js Tour.js Landing.js licenses.txt $out/
  '';
}
