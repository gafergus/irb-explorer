{
  description = "VIA — Virtual IRB Assistant, an IRB pre-review pipeline";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-24.11";
    flake-utils.url = "github:numtide/flake-utils";
  };

  outputs = { self, nixpkgs, flake-utils }:
    flake-utils.lib.eachDefaultSystem (system:
      let
        pkgs = import nixpkgs { inherit system; };
      in
      {
        devShells.default = pkgs.mkShell {
          buildInputs = with pkgs; [
            python312
            python312Packages.pip
            python312Packages.virtualenv
            # Docling + parsing dependencies
            poppler_utils
            tesseract
            # Convenience tooling
            gnumake
            curl
            sqlite
          ];

          shellHook = ''
            echo "irb_explorer dev shell"
            echo "  python:   $(python --version)"
            echo "  poppler:  $(pdftotext -v 2>&1 | head -n1)"
            echo "  tesseract: $(tesseract --version 2>&1 | head -n1)"
            test -d .venv || python -m venv .venv
            echo "Activate with: source .venv/bin/activate"
          '';
        };
      });
}
