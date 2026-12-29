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
        browserTools = {
          CHROMIUM = "${pkgs.chromium}/bin/chromium";
          PLAYWRIGHT = "${pkgs.playwright-driver}/index.mjs";
          FONTCONFIG_FILE = pkgs.makeFontsConf {
            fontDirectories = [ pkgs.dejavu_fonts pkgs.liberation_ttf pkgs.noto-fonts-color-emoji ];
          };
        };
        # Capture inputs exclude generated screenshots and release artifacts.
        flaskSources = pkgs.lib.fileset.toSource {
          root = ./.;
          fileset = pkgs.lib.fileset.unions (map (name: ./. + ("/" + name))
            (builtins.filter (pkgs.lib.hasSuffix ".py") (builtins.attrNames (builtins.readDir ./.))));
        };
        web = import ./frontend { inherit pkgs; };
        elmChecks = import ./frontend/checks.nix { inherit pkgs; };
        pages = pkgs.runCommand "reclip-pages" {
          nativeBuildInputs = [ pkgs.nodejs pkgs.pandoc ];
        } ''
          ln -s ${./site} site
          ln -s ${./README.md} README.md
          mkdir "$out"
          ln -s ${web}/Tour.js Tour.js
          ln -s ${web}/Landing.js Landing.js
          ln -s ${web}/licenses.txt licenses.txt
          node site/generate.mjs
          mv README.html index.html "$out/"
        '';
      in
      {
        packages.pages = pages;
        checks.${if system == "x86_64-linux" then "workspace" else null} =
          self.packages.${system}.screenshots.overrideAttrs (_: {
            name = "reclip-workspace";
            TEST_WORKSPACE = "1";
          });
        packages.web = web;
        checks.web = web;
        checks.elm = elmChecks;
        checks.${if system == "x86_64-linux" then "walkthrough" else null} =
          pkgs.runCommand "reclip-walkthrough-test" browserTools ''
            export HOME=$TMPDIR
            ln -s ${./site} site
            mkdir docs
            ln -s ${pages}/README.html docs/README.html
            ln -s ${pages}/index.html docs/index.html
            ln -s ${./docs/icon.png} docs/icon.png
            ${pkgs.nodejs}/bin/node site/browser.mjs
            touch "$out"
          '';

        # The service never depends on Chromium. This check only
        # receives the rendered template, static files and synthetic replies.
        packages.${if system == "x86_64-linux" then "screenshots" else null} =
          pkgs.runCommand "reclip-screenshots" (browserTools // {
            nativeBuildInputs = [ pythonEnv pkgs.nodejs pkgs.libwebp ];
          }) ''
          export HOME=$TMPDIR RECLIP_CONFIG_DIR=$TMPDIR/config RECLIP_CACHE_DIR=$TMPDIR/cache
          mkdir -p "$out" site
          cp ${flaskSources}/*.py .
          cp -r ${./templates} templates
          mkdir static
          ln -s ${web}/Main.js static/Main.js
          ln -s ${./static/device.js} static/device.js
          ln -s ${./static/favicon.svg} static/favicon.svg
          ln -s ${./static/app.webmanifest} static/app.webmanifest
          ln -s ${./static/icon-180.png} static/icon-180.png
          ln -s ${./static/icon-192.png} static/icon-192.png
          ln -s ${./static/icon-512.png} static/icon-512.png
          ln -s ${web} web
          ln -s ${./frontend} frontend
          cp ${./site/ports.mjs} site/ports.mjs
          cp ${./site/workspace.mjs} site/workspace.mjs
          cp ${./site/capture.mjs} site/capture.mjs
          cp ${./site/example.json} site/example.json
          cp ${./site/night.svg} site/night.svg
          mkdir tests
          cp ${./tests/__init__.py} tests/__init__.py
          cp ${./tests/test_ui_template.py} tests/test_ui_template.py
          python - <<'PY'
          from app import app
          from pathlib import Path
          from tests.test_ui_template import render_after_upgrade
          with app.test_client() as client:
              Path("index.html").write_bytes(render_after_upgrade(client).data)
              actions = client.get("/api/actions")
              assert actions.status_code == 200
              Path("actions.json").write_bytes(actions.data)
          PY
          if [ -n "''${TEST_WORKSPACE:-}" ]; then
            ${pkgs.ffmpeg}/bin/ffmpeg -v error -f lavfi -i color=c=blue:s=160x90:r=10:d=30 \
              -an -c:v libvpx -threads 1 play.webm
          fi
          node site/capture.mjs
        '';

        packages.default = pkgs.stdenv.mkDerivation {
          pname = "reclip";
          version = "0.1.0";
          src = ./.;

          nativeBuildInputs = [ pkgs.makeWrapper ];
          buildInputs = [ pythonEnv pkgs.ffmpeg ];

          dontBuild = true;

          installPhase = ''
            cmp static/Main.js ${web}/Main.js
            cmp static/licenses.txt ${web}/licenses.txt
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
            pkgs.nodejs # Browser adapter and publishing tests.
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

          # Linux build sandboxes lack /usr/bin/env. Keep the checkout's
          # portable shebang and resolve Bash only in the isolated test tree.
          postPatch = ''
            patchShebangs --build bin/reclip
          '';

          checkPhase = ''
            export HOME=$TMPDIR
            export RECLIP_CONFIG_DIR=$TMPDIR/reclip-config
            cmp static/Main.js ${web}/Main.js
            cmp static/licenses.txt ${web}/licenses.txt
            test -e ${elmChecks}
            node site/check.mjs ${pages}/README.html
            bash ./big_o --in-shell
            python -m pytest tests/ -v
          '';

          doCheck = true;

          installPhase = ''
            mkdir -p $out
            echo "tests passed" > $out/result
          '';
        };

        # Retain check and revert support for older installations.
        # oMLX 0.3.9 includes https://github.com/jundot/omlx/pull/1116.
        apps.fix-omlx = {
          type = "app";
          meta = {
            description = "Legacy Whisper workaround for the oMLX 0.3.8 macOS app only";
          };
          program = toString (pkgs.writeShellScript "fix-omlx" ''
            export PATH="${pkgs.python312}/bin:$PATH"
            exec ${./scripts/fix-omlx-stt.sh} "$@"
          '');
        };
      }
    );
}
