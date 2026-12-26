# Google sign-in and cloud deployment

How to switch on Google sign-in, put the coach on Google Cloud Run, and **stop paying for it afterwards**. Design and reasons (in Chinese): [v4/E15](v4/E15_Google登入_雲端部署.md).

## Which version to use

| | Laptop, `--profile demo` | Laptop and tunnel | Cloud Run, `--profile cloud` |
|---|---|---|---|
| Camera | Laptop or phone | Laptop and phones | Each person's own device |
| Address | `127.0.0.1:8765` | Random, new every time | Fixed `https://….run.app` |
| Google sign-in | Yes, at `http://localhost:8765` | No, the address changes | Yes |
| Multiplayer, set review, local AI | Yes | Yes | **No** |
| Cost | None | None | **Charged while it runs** |

## 1. Create the Google client

1. Create a project in the [Google Cloud Console](https://console.cloud.google.com/) and note its **project ID**.
2. **Google Auth Platform → Branding**: app name and email. Leave the home page, policy links, domains and logo empty.
3. **Audience**: External, stay in *Testing*, and add the Gmail address of everybody who will sign in as a test user.
4. **Clients → Create client → Web application**. Under **Authorized JavaScript origins** add `http://localhost` and `http://localhost:8765`.
5. Copy the **client ID** (it ends in `.apps.googleusercontent.com`). It is not secret. The **client secret** is not used: do not copy it anywhere.

"Authorized redirect URIs" stays empty.

## 2. Try it on the laptop

Use a separate data folder, so that the test does not touch real records:

```powershell
cd D:\Projects\coach
$old = $env:COACH_DATA_DIR
$env:COACH_DATA_DIR = "D:\proj\data-google"
New-Item -ItemType Directory -Force "$env:COACH_DATA_DIR\cache" | Out-Null
Copy-Item "$old\cache\audio" "$env:COACH_DATA_DIR\cache\" -Recurse -Force
$env:COACH_GOOGLE_CLIENT_ID = "<client ID>"
uv run python -m coach.web --profile demo --set features.google_login=true
```

Open `http://localhost:8765`. Google does not accept `127.0.0.1`.

Check: sign in → do a few reps → XP and history appear → sign out → they are gone → sign in → they are back.

> Linking an existing player to Google hides that player's records from everybody who is not signed in. Do not do this with the player you use for a demo.

## 3. Deploy

You need billing on the project. **Set a budget alert first.** Docker is not needed: Google builds the image from the `Dockerfile`.

```powershell
winget install Google.CloudSDK            # then open a new PowerShell 7 window
gcloud auth login
```

The script takes the model and voice files from the project folder. If yours are elsewhere, copy them. Git ignores both folders:

```powershell
cd D:\Projects\coach
Copy-Item "$env:COACH_MODELS_DIR\pose_landmarker_full.task","$env:COACH_MODELS_DIR\pose_landmarker_lite.task" models\
New-Item -ItemType Directory -Force data\cache | Out-Null
Copy-Item "$env:COACH_DATA_DIR\cache\audio" data\cache\ -Recurse -Force
```

```powershell
pwsh tools/deploy_cloud.ps1 -Project <project ID> -ClientId <client ID> -Show    # print the commands only
pwsh tools/deploy_cloud.ps1 -Project <project ID> -ClientId <client ID>          # asks for "yes" before it runs
```

Then add the resulting `https://….run.app` address to **Authorized JavaScript origins** of the client.

### What is uploaded

`.gcloudignore` blocks everything and then allows single folders: source, cards, knowledge, texts, settings, the two pose models and the voice files. Recordings, player data and `.env` files stay on the laptop.

## 4. Check it

On a phone with mobile data, not the same Wi-Fi:

1. Agree to the notice and sign in, or continue as a guest.
2. Do 3 squats. The count is right and the phone speaks.
3. Sign out and in again. The record is still there.
4. Deploy again and repeat step 3. **This has not been confirmed yet.** If records disappear, call the cloud version a demo without storage.

## 5. Stop it

One machine is kept ready, so it **costs money even when nobody uses it**.

```powershell
pwsh tools/deploy_cloud.ps1 -Project <project ID> -Stop      # no machine while idle; the address stays
pwsh tools/deploy_cloud.ps1 -Project <project ID> -Delete    # remove the service
```

`-Delete` keeps the storage bucket with the user data. Delete the bucket in the console when nobody needs it.

## Problems

| Symptom | Fix |
|---|---|
| `origin_mismatch` | In **Clients** (not Branding), add the exact address you opened: with `https://`, without a path or a final `/`. *Error details* on Google's page shows the expected value. A change can take minutes, sometimes hours |
| "Access blocked" for one person | Add the Gmail address under **Audience → Test users** |
| No Google button | `COACH_GOOGLE_CLIENT_ID` is missing, or the page was opened at `127.0.0.1` |
| `gcloud` not found | Open a new window from the Start menu, not a new tab |
| The script reports missing files | Copy the model and voice files (section 3) |
| An error about `--add-volume` | Deploy once with `-NoData`. Records are then lost at every restart |

## How it is protected

- Nobody is a local administrator, not even with a forged `localhost` header. Without signing in only the notice page opens.
- Every request is tied to one player. Other people's pages answer 403 or 404.
- The program checks Google's signature itself and stores only the account's fixed number and the display name.
- Guest data is deleted after 24 hours. "Account and my data" deletes everything at once.
- Sign-ins and starts are limited per minute, and at most 4 people can train at the same time.

## Why there are no rooms in the cloud yet

On the laptop, a room is controlled by whoever sits in front of it. The cloud has no such person. The next step is to give the room to the **account** that created it: only the owner starts and ends a match, others join with the code, and only members see each other. Scoring, countdown and split screen can stay as they are. Do not simply switch on `features.rooms` in the cloud profile; the configuration check refuses it.
