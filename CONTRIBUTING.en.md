# Contributing

[繁體中文](CONTRIBUTING.md)

## Report a problem

Open an issue with the coordinates shown on screen, a screenshot and your browser version. Issues in English are welcome. If the map data itself is wrong, such as a street name or a footprint, please fix it in OpenStreetMap. The fix arrives with the next data update.

## Send a pull request

1. For larger changes, open an issue first.
2. Branch from `main`. Keep each pull request to one change.
3. Run the checks:

   ```
   python tools/check.py
   cd landscape/web && npm ci && npm run build
   python ../../tools/smoke.py   # needs Chrome and pip install playwright
   ```

4. If the change affects the picture, attach before and after images from the same position.

Do not hand-edit generated output for a single location. Change the rule that produced it. Do not commit raw data, street-level imagery or personal information. Models and textures belong only in `landscape/sample/shared/`, and the pull request must state their source and license.

If you use an AI agent, also follow [AGENTS.md](AGENTS.md) (in Chinese).

## Releases

`main` must always run. The maintainer publishes a release when a set of changes is complete and updates [CHANGELOG.md](CHANGELOG.md).
