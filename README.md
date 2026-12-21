# DFW development tracker

A map of development and infrastructure projects in Dallas-Fort Worth.

Live at https://mattwaskow.github.io/dfw-tracker/

- Map: Google Maps JavaScript API (Map and Aerial views)
- Data and photos: Firebase (Firestore, Storage), Google sign-in
- Hosting: GitHub Pages, published by `.github/workflows/pages.yml` on every push to `main`

## Files

- `index.html`: the whole app
- `config.js`: public keys (the Maps key is restricted to this site; data access is controlled by Firebase security rules set in the Firebase console)
- `vendor/firebase.js`: Firebase web SDK 13.5.1 (app, auth, firestore, storage), bundled with esbuild
- `inbox/projects.json`: projects to add. When the owner next opens the site signed in, each new entry is copied into Firestore once. Anything in this file is public.

Shapes are stored in Firestore as `path` / `area` lists of `{lng, lat}`; the app works with `[lng, lat]` pairs.
