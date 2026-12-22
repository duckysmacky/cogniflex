import logging
import sys
from pathlib import Path

from cogniflex_inference.proto import ensure_generated_proto


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)

# src/cogniflex_inference/__main__.py -> inference/
service_root = Path(__file__).resolve().parents[2]
project_root = service_root.parent
generated_dir = service_root / "generated"
proto_dir = project_root / "proto"

sys.path.insert(0, str(generated_dir))


def main() -> None:
    if not ensure_generated_proto(proto_dir, generated_dir):
        logging.error("Cannot start server without generated proto files")
        sys.exit(1)

    # Imports the generated stubs, so it has to come after generation
    from cogniflex_inference.server import serve

    serve(service_root, project_root)


if __name__ == "__main__":
    main()
