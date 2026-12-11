# CI/CD (GitHub Actions)

Two workflows in `.github/workflows/`:

| Workflow | When | What |
|---|---|---|
| `ci.yml` | every push to `main`, every pull request, by hand | server pytest, PWA Vitest + build, Android unit tests (skipped without the debug Firebase secret, e.g. on forks) |
| `play-release.yml` | a version tag on `main` (`v1.2.3` -> production, `v1.2.3-rc1` / any `-suffix` -> internal test), or by hand: Actions -> "Play release" -> Run workflow (track, status, optional version - empty = last tag + 1; the run then tags the commit `v<version>`) | Android unit tests, signed Play bundle (`-Pplay -PappVersion=<version>`: the versionName is the tag's version), release notes from the newest `CHANGELOG.md` section (`.github/scripts/whatsnew.py`, 500 characters per language), upload to the track (status `completed` or `draft`), bundle + R8 mapping kept as an artifact for 30 days |

The Playwright e2e suite and the emulator checks stay local. Server + PWA are still deployed with `bash deploy/deploy.sh`.
The very first Play upload had to be manual (Google requires it); since then the API works.
While the app has never been published (Google calls it a "draft app") the API only accepts **draft** releases:
the first production release (1.0.0, 2026-11-30) went up with Run workflow -> `production` + `draft` and was sent for
review by hand in the Play Console. From the second release on, tags / `completed` work.

## Secrets (repository environment `play` + repository secrets)

The repo is public: secrets only ever go into GitHub's encrypted secrets, never into files in the repo. Pull requests from
forks get no secrets.

| Secret | Content | Where it comes from |
|---|---|---|
| `PLAY_SERVICE_ACCOUNT_JSON` | JSON key of a Google Cloud service account with release rights in the Play Console | see below |
| `ANDROID_UPLOAD_KEYSTORE_BASE64` | `secrets/momentum-upload.jks`, base64 | `base64 -w0 secrets/momentum-upload.jks` |
| `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD` | the values of `android/keystore.properties` | that file (no `\`, `=` or `:` in them, it's written as a .properties file) |
| `GOOGLE_SERVICES_RELEASE_JSON` | `android/app/src/release/google-services.json` (Firebase `momentum-4759c`) | that file |
| `GOOGLE_SERVICES_DEBUG_JSON` | `android/app/google-services.json` (debug builds; also needed by `ci.yml` -> set it as a repository secret, not only in the environment) | that file |

`gh secret set NAME --env play < file` / `gh secret set NAME < file` set them from the files without printing them.
Optional: in Settings -> Environments -> `play` add the owner as required reviewer, so every release run waits for an OK.

## The Play service account (once)

1. Google Cloud console, project `momentum-4759c` (or any project of the company account): APIs & Services -> enable
   **Google Play Android Developer API**.
2. IAM & Admin -> Service accounts -> create `play-publisher` (no project roles needed) -> Keys -> Add key -> JSON.
   That file is `PLAY_SERVICE_ACCOUNT_JSON` (then delete the downloaded copy).
3. Play Console -> **Users and permissions** -> Invite new users -> the service account's e-mail -> app **Momentum** ->
   permissions: *Release to testing tracks* and *Release apps to production, exclude devices, and use Play App Signing*
   (plus *Manage testing tracks and edit tester lists*). It can take a while until Google accepts the new account.

## Release

1. Write the user-facing points into a new `CHANGELOG.md` section (DE + EN) - they become Play's "What's new".
   For a special release write the notes by hand into `docs/play/release-notes/<version>/whatsnew-de-DE` and
   `whatsnew-en-US` (max. 500 characters each) - the pipeline then takes those instead (the 1.0.0 launch does).
   Also when a release spans several CHANGELOG sections (the pipeline only reads the newest one; 1.0.1 does).
2. Internal test first: `git tag v1.0.1-rc1 && git push origin v1.0.1-rc1` (or Run workflow -> `internal`) -> test on
   the phone.
3. Then `git tag v1.0.1 && git push origin v1.0.1` -> production, sent to Google's review (or Run workflow ->
   `production`; status `draft` only prepares it in the Play Console). Only commits on `main` are released.

In the app (`android/.../data/PlayUpdate.kt`, Play builds): a newer version on Play is offered at once (Play's download
dialog, then a "restart" bar). Must-update = Run workflow with `mandatory` ticked (in-app update priority 5; tags are
always 0): the apps block until it's installed. Play reports the priority of the NEWEST release only - a normal release
right after a must-update lifts the must for players still older than it.
Test it with two internal builds: install `-rc1` from Play, then tag `-rc2` - opening the app offers it (verified
with 1.0.4-rc1 -> rc2 on 2026-12-11; don't tap "update" in the Play Store meanwhile, Play may report it with a delay).

versionCode is the build minute (always increasing); versionName = the tag's version (`1.0.1`), local builds without
`-PappVersion` keep `1.0.<yyMMdd.HHmm>`.
