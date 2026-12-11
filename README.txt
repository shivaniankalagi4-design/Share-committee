MULTICOLOUR INSTRUMENT ICONS - SHARE COMMITTEE

This is a one-file update for the previously supplied server-rendered icon version.

1. Stop Flask with Ctrl+C.
2. Back up templates/_instrument_icons.html.
3. Replace that file with the supplied templates/_instrument_icons.html.
4. Keep app.py, share_core.py, borrower_terms.py, index.html, base.html, CSS, JS and instruments.db unchanged.
5. Save, run python app.py, sign in and open /equipment. Press Ctrl+F5.

Every icon has explicit SVG fill colours: coloured bodies, screens, lenses and controls. Colours do not depend on a CDN, JavaScript or currentColor CSS. Existing sizing classes remain compatible.

If black-and-white output remains, confirm that the saved file contains fill="#FBBF24" and that the equipment page source contains the same. Check browser accessibility/forced-colour settings only after verifying the correct file is served. Do not disable accessibility settings without considering the user's needs.

Ten named instrument types and a generic fallback are included. No database migration, credential change or new Python dependency is needed.
