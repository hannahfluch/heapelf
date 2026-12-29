{
  description = "heapelf";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.11";

  outputs =
    { nixpkgs, ... }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
      project = (builtins.fromTOML (builtins.readFile ./pyproject.toml)).project;
      heapelf = pkgs.python3Packages.buildPythonApplication {
        pname = project.name;
        inherit (project) version;
        pyproject = true;

        src = pkgs.lib.fileset.toSource {
          root = ./.;
          fileset = pkgs.lib.fileset.unions [
            (pkgs.lib.fileset.fileFilter (file: file.hasExt "py") ./heapelf)
            (pkgs.lib.fileset.fileFilter (file: file.hasExt "py") ./tests)
            ./pyproject.toml
            ./README.md
          ];
        };

        build-system = [ pkgs.python3Packages.setuptools ];
        nativeCheckInputs = [
          pkgs.stdenv.cc
          pkgs.util-linux
        ];
        installCheckPhase = ''
          python -m unittest discover -s tests -v
        '';
        pythonImportsCheck = [ "heapelf.cli" ];

        meta = {
          inherit (project) description;
          mainProgram = project.name;
        };
      };
    in
    {
      packages.${system} = {
        inherit heapelf;
        default = heapelf;
      };
      checks.${system}.heapelf = heapelf;

      devShells.${system}.default = pkgs.mkShell {
        packages = [
          pkgs.python3
          pkgs.uv
          pkgs.util-linux
        ];
      };

      formatter.${system} = pkgs.nixfmt;
    };
}
