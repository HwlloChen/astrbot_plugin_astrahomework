# GLightbox vendor provenance

Project: GLightbox by Biati Digital
Repository: https://github.com/biati-digital/glightbox
Release tag: v3.3.1
License: MIT (verbatim upstream license included as `GLIGHTBOX-LICENSE.md`).

These are complete, unmodified upstream distribution files. No library source or functionality was changed, and no re-minification was performed. The existing 40,000-byte JavaScript prefix was verified against upstream, then completed with the remaining official bytes. Files were fetched through network stdout and saved using IDE built-in file-write tools only.

## Sources and SHA-256

- glightbox.min.js
  - Source: https://raw.githubusercontent.com/biati-digital/glightbox/v3.3.1/dist/js/glightbox.min.js
  - Size: 56,343 bytes
  - SHA-256: c67c59cdf980793b0216c9de9c6ebf688418838822af1e50b09439e3aa289ff3
- glightbox.min.css
  - Source: https://raw.githubusercontent.com/biati-digital/glightbox/v3.3.1/dist/css/glightbox.min.css
  - Size: 13,749 bytes
  - SHA-256: 6d3f62d4d17969f9c70e9438cf671004725019e868123f2ebc295a006f8d5d2d
- GLIGHTBOX-LICENSE.md
  - Source: https://raw.githubusercontent.com/biati-digital/glightbox/v3.3.1/LICENSE.md
  - Renamed locally so it cannot be mistaken for this plugin's own license.
  - Size: 1,096 bytes
  - SHA-256: 41555b530e2e4e65cc9956cf581f69942fd29fac9400e76b136f504f49e157f4

## Verification

All three local files were compared byte-for-byte with freshly fetched upstream files: identical. SHA-256 checksums therefore match upstream. `node --check glightbox.min.js` passed.

Application integration and all other existing files were left untouched.
