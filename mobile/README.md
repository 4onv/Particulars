# Particulars for Expo Go

Open the evidence workspace on an iPhone or Android phone. The app starts on the
[public demo](https://4onv.github.io/Particulars/), uses the same material and review
pages as the website, and opens the phone’s share sheet for JSON and CSV dossiers.
Choose **English**, **Français** or **Español** in the header and tap the moon to switch
appearance. The phone remembers these settings for the loading screen, connection
errors, and dossier-sharing messages.

In **Document vault**, search by filename or purchase order and tap a row to open it.
**Full document** opens a citation inside the app. Use the Android Back button or
the iOS back gesture to return to your review.

## Run on your phone

1. Install [Expo Go for SDK 58](https://expo.dev/go?sdkVersion=58) on the phone.
   Connect your computer and phone to the same Wi-Fi network.
2. From the repository root, run the following with Node.js LTS.

   ```sh
   cd mobile
   npm ci
   npm start
   ```

3. Scan the terminal QR code with Camera on iOS or the scanner in Expo Go on
   Android. Open **Request missing evidence**, review the sample supplier reply
   and verify its origin. From **Export updated dossier**, choose **Download JSON**
   and select a destination in the native share sheet.

## Use a private workspace

The default demo uses fictional records. To review your own files, run the local
Particulars server on a trusted Wi-Fi network where the phone can reach it. Point
the app at that server by adding the following to a local `.env.local` file inside
`mobile/`. Substitute the computer’s LAN address and listening port.

```dotenv
EXPO_PUBLIC_WORKSPACE_URL=http://192.168.1.20:8000/
```

Restart Expo and reload the app. Open the same address in the phone’s browser to
check connectivity. On a physical phone, `localhost` refers to the phone itself.
The device loads records directly from the chosen server. The Expo project contains
the app shell, and the ignored environment file contains your server address.
