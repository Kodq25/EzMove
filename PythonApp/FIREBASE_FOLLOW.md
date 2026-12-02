# Firebase Follow Me

Follow Me now uses the same Firebase project for mobile location updates,
four-digit web codes, and the Vercel viewer. Firebase Cloud Functions securely
create and resolve codes, while Realtime Database stores live locations. The
Vercel viewer does not call the Render API. Firestore remains separate for
saved-place sync. Old Render link URLs and PINs are not transferred.

## Set up the Firebase project

1. Keep Firebase Anonymous sign-in enabled for the mobile app and web viewer.
2. Confirm Realtime Database is enabled for project `ezmove-b6da2` and its URL
   matches `firebase.database_url` in the mobile app's private
   `PythonApp/config.json`.
3. Publish `PythonApp/database.rules.json` to **Realtime Database > Rules**.
   The root denies access to all other paths. If the database serves another
   app, merge that app's rules without adding a permissive root read/write.
4. In `web-app/firebase-config.js`, fill in the Firebase Web App settings
   (`apiKey`, `authDomain`, `projectId`, `appId`, and `databaseURL`) from
   Firebase Console > Project settings > Your apps. These are public client
   settings; never put a service-account/private key in this file.
5. Deploy the trusted PIN functions from the repository root:

   ```powershell
   cd functions
   npm install
   cd ..
   firebase deploy --only database,functions --project ezmove-b6da2
   ```

   At deploy time, set the Functions parameter `FOLLOW_LINK_ORIGIN` to the
   Vercel site's HTTPS origin, such as `https://ezmovegh.vercel.app`.
   `functions/index.js` defaults to that origin if the parameter is not set.
6. Deploy the repository's `web-app` service on Vercel. Test a new Follow Me
   link only after the database rules, Functions, web config, and Vercel page
   are deployed.

Cloud Functions deployment requires the Firebase **Blaze** plan, which links a
Cloud Billing account to the project. The Firebase documentation recommends
budget alerts and spend caps. The project owner must decide whether to enable
billing; this repository change does not change the Firebase plan. Firebase
documents the requirement and billing controls in its [Cloud Functions guide](https://firebase.google.com/docs/functions/) and [billing FAQ](https://firebase.google.com/docs/functions/faq-and-troubleshooting).

## Link behavior

- The mobile host creates a web code only during an active navigation route and
  confirms sharing consent. Firebase Functions generate a session ID and reserve
  a unique four-digit code while that session is active. The code is stored as a
  salted scrypt hash; its lookup index is not readable by clients.
- The viewer signs in anonymously and verifies the PIN through a callable
  Firebase Function. The viewer can open `/join` and enter only the code; the
  function resolves it to the active session and grants that UID membership.
  The web client then reads the destination and live participants from
  Realtime Database, polling for updates while the page is open.
- The host alone updates the destination or ends the link. Authenticated members
  can publish only their own location. Database rules validate coordinates,
  accuracy, timestamps, membership, and expiry; PIN hashes and attempt counts
  cannot be read by clients.
- Links expire after 5–120 minutes. Code attempts are limited per Firebase UID
  and request IP, and host link creation is rate-limited by Firebase UID. The viewer requests GPS permission
  before publishing its own location. Stop Following removes that viewer's
  current location.
- The functions use Firebase Admin credentials provided by the trusted runtime;
  do not create or upload a service-account key for the mobile app, web app, or
  Git repository.

## Existing mobile sessions

The rules continue to cover `followV1/sessions` and `followV1/invites` used by
older installed app versions. New shares from the updated Follow Me screen use
the four-digit web-code flow. Rebuild/install the APK after updating the app;
publishing to GitHub does not update an APK already installed on a phone.

The database client API key cannot deploy rules. Publishing rules requires a
Firebase administrator login. Firebase CLI users can deploy database rules
with `firebase deploy --only database --project ezmove-b6da2`.
