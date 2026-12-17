{
  description = "ReClip — self-hosted video/audio downloader web UI (yt-dlp + Flask)";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    flake-utils.url = "github:numtide/flake-utils";
    # yt-dlp tracks YouTube's countermeasures (bot checks, SABR), so it gets
    # its own nixpkgs pin, bumped alone with `nix flake update nixpkgs-ytdlp`.
    nixpkgs-ytdlp.url = "github:NixOS/nixpkgs/nixos-unstable";
    # Speaker diarization C FFI (sibling project). Provides lib/include/bin;
    # consumed via ctypes in diarizer.py.
    speakrs-ffi = {
      url = "github:pmarreck/speakrs_ffi";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { self, nixpkgs, nixpkgs-ytdlp, flake-utils, speakrs-ffi }:
    flake-utils.lib.eachDefaultSystem (system:
      let
        pkgs = import nixpkgs { inherit system; };
        yt-dlp = nixpkgs-ytdlp.legacyPackages.${system}.yt-dlp;

        python = pkgs.python312;

        # Python libraries — yt-dlp and gallery-dl are used as subprocesses.
        # gallery-dl ships via Nix only (not requirements.txt) so we don't
        # have to pin two dependency systems. It's a top-level pkg, not in
        # python3Packages, so it's added to buildInputs separately below.
        pythonEnv = python.withPackages (ps: with ps; [
          flask
          requests
          pytest
          responses
        ]);

        # speakrs_ffi only targets aarch64-darwin + {x86_64,aarch64}-linux;
        # degrade gracefully elsewhere (diarization simply unavailable).
        speakrsPkg = speakrs-ffi.packages.${system}.default or null;
        speakrsLib = if speakrsPkg == null then "" else
          "${speakrsPkg}/lib/libspeakrs_ffi${if pkgs.stdenv.hostPlatform.isDarwin then ".dylib" else ".so"}";
        speakrsOrtLib = if speakrsPkg == null then "" else speakrsPkg.passthru.ortLib;
      in
      {
        packages.default = pkgs.stdenv.mkDerivation {
          pname = "reclip";
          version = "0.1.0";
          src = ./.;

          nativeBuildInputs = [ pkgs.makeWrapper ];
          buildInputs = [ pythonEnv pkgs.ffmpeg ];

          dontBuild = true;

          installPhase = ''
            mkdir -p $out/share/reclip $out/bin
            cp -r app.py cli.py filenames.py playlist_archive.py playlist_snapshot.py transcript_profile.py prompt_templates.py config.py cache.py llm_client.py service.py media_extractor.py media_formats.py transcription_chunks.py actions.py diarizer.py speakers.py paragraphize.py templates static assets $out/share/reclip/
            makeWrapper ${pythonEnv}/bin/python $out/bin/reclip \
              --add-flags "$out/share/reclip/app.py" \
              --prefix PATH : ${pkgs.lib.makeBinPath [ pkgs.ffmpeg yt-dlp pkgs.gallery-dl ]} \
              ${pkgs.lib.optionalString (speakrsPkg != null) ''--set-default RECLIP_SPEAKRS_LIB "${speakrsLib}" --set-default ORT_DYLIB_PATH "${speakrsOrtLib}"''}
          '';
        };

        # Interpreter, tools and diarization dylibs for the launchd/systemd
        # service, which runs live source from the checkout. service.py
        # realizes this with `nix build .#runtime --out-link .service-runtime`
        # (an indirect GC root), so the service file names only stable links.
        packages.runtime = pkgs.buildEnv {
          name = "reclip-runtime";
          paths = [ pythonEnv pkgs.ffmpeg yt-dlp pkgs.gallery-dl ];
          pathsToLink = [ "/bin" ];
          postBuild = pkgs.lib.optionalString (speakrsPkg != null) ''
            mkdir -p $out/lib
            ln -s ${speakrsLib} $out/lib/
            ln -s ${speakrsOrtLib} $out/lib/
          '';
        };

        devShells.default = pkgs.mkShell {
          buildInputs = [
            pythonEnv
            pkgs.nodejs # Browser polling tests only; not part of the service runtime.
            pkgs.ffmpeg
            yt-dlp
            pkgs.gallery-dl
          ];

          shellHook = ''
            ${pkgs.lib.optionalString (speakrsPkg != null) ''
              export RECLIP_SPEAKRS_LIB="''${RECLIP_SPEAKRS_LIB:-${speakrsLib}}"
              export ORT_DYLIB_PATH="''${ORT_DYLIB_PATH:-${speakrsOrtLib}}"
            ''}
            echo "ReClip dev shell — python, flask, yt-dlp, gallery-dl, ffmpeg all available"
            echo "Run: python app.py"
          '';
        };

        checks.test = pkgs.stdenv.mkDerivation {
          name = "reclip-test";
          src = ./.;

          nativeBuildInputs = [ pythonEnv pkgs.nodejs pkgs.ffmpeg ];

          dontBuild = true;

          checkPhase = ''
            export HOME=$TMPDIR
            export RECLIP_CONFIG_DIR=$TMPDIR/reclip-config
            python -m pytest tests/ -v
          '';

          doCheck = true;

          installPhase = ''
            mkdir -p $out
            echo "tests passed" > $out/result
          '';
        };

        # Idempotently patch a locally-installed oMLX.app so its bundled
        # transformers can construct WhisperProcessor (works around a
        # mistral_common <1.10 vs transformers 5.x version mismatch in the
        # oMLX 0.3.x bundle). Run with: `nix run .#fix-omlx`
        # See scripts/fix-omlx-stt.sh for the full explanation + revert/check
        # modes. Upstream tracking issue: jundot/omlx (TBD).
        apps.fix-omlx = {
          type = "app";
          meta = {
            description = "Patch a locally-installed oMLX.app so STT (Whisper) works";
          };
          program = toString (pkgs.writeShellScript "fix-omlx" ''
            export PATH="${pkgs.python312}/bin:$PATH"
            exec ${./scripts/fix-omlx-stt.sh} "$@"
          '');
        };
      }
    );
}
