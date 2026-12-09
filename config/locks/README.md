# Environment lock

`linux-64.explicit.txt` records the 361 Conda packages in the `dataskunk` environment, with SHA-256 package hashes and no authentication information. It is platform-specific and does not pin the operating system, CPU features or external provider metadata. The captured environment had no pip-only packages.

To reproduce on compatible Linux x86-64, use `conda create --name dataskunk-replay --file config/locks/linux-64.explicit.txt`; use `--offline` only when every package is already cached. A local `--offline --dry-run` succeeded; this does not prove a fresh host has the packages. Install the project itself separately or set `PYTHONPATH=src`. Do not reuse the existing `dataskunk` name for a reproduction test.
