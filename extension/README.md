# Cogniflex browser extension

The main way to use Cogniflex: a Chrome extension that finds likely AI-generated content on the pages you open. To install a ready build, see [Install](../README.md#install) in the main README.

## What it does

**On the page.** With detection switched on in the popup, the extension picks up text blocks longer than the configured minimum and images, sends them for analysis and outlines them by verdict. Hover over an outlined element to see the confidence. New content is picked up as the page changes.

**In the popup.** Paste text or drop a file to analyze it on its own.

Videos are also sent for analysis, but the server does not support them yet and rejects them.

## Settings

| Setting | Default |
|---|---|
| Language | Browser language (English or Russian) |
| Minimum text length | 1000 characters, at least 100 |
| Server address | `https://cogniflex.nikdor.xyz` |

To use a local server, set the address to `http://127.0.0.1:8080`.

## Permissions

- **Access to all sites** - to find and outline content on any page you open, and to download its images for analysis
- **Storage** - to remember your settings
- **Active tab and scripting** - to work with the current page

Content goes only to the server from the settings. Nothing is analyzed on the page while detection is off.

## Development

You need Node 24 and yarn 1.

```bash
cd extension
yarn install
yarn start        # development build with live reload
```

Open `chrome://extensions`, turn on **Developer mode**, click **Load unpacked** and select `extension/dist`.

```bash
yarn build        # production build in dist/ and a zip in release/
yarn lint
yarn format:check
yarn ts:check
```

To build with another default server, set `VITE_API_BASE_URL` in the root `.env`.

