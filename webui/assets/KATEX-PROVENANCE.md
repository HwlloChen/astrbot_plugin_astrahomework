# KaTeX 0.16.22

Official, unmodified distribution from the KaTeX npm package:
https://registry.npmjs.org/katex/-/katex-0.16.22.tgz

Upstream: https://github.com/KaTeX/KaTeX/tree/v0.16.22

License: MIT, retained verbatim in `KATEX-LICENSE`. The npm tarball ships only
that `LICENSE` file, and the upstream README's "License" section states KaTeX is
MIT-licensed, so the `dist/fonts/` files are redistributed under the same MIT
grant without any separate font license. No file was modified.

Copied `dist/katex.min.js`, `dist/katex.min.css` and all files in
`dist/fonts/`. These are served locally, never through a runtime CDN.
All three upstream font formats are retained for CSS fallback compatibility.
Only explicitly named vendor files are public; provenance and licenses are not.

Copyright (c) 2013-2020 Khan Academy and other contributors, as stated in
`KATEX-LICENSE`.

SHA-256:

- npm archive: `e9e0d167db3175481cbadaff38e8d90b130f6a3ddb451a47e43c577fd511f365`
- katex.min.js: `e8d885505949f3a5f4abdd5dd0d53696bd1371ad26ffbf4f310dcd77c8cdae89`
- katex.min.css: `19095127357ed6d29fe0a63a6b000c913a89f7f1963b765dd3715e97c9852e75`

The server uses markdown-it-py CommonMark with HTML and images disabled;
mdit-py-plugins dollarmath recognizes `$...$` inline and `$$...$$` blocks.
Equation labels are disabled because they introduce model-controlled attributes.
Math remains escaped text without JavaScript. The original Markdown is always
available through a native details element, including on insecure HTTP origins
where the browser clipboard API is unavailable.

The application invokes KaTeX only on parser-produced math nodes, never on code
blocks or arbitrary HTML. `trust: false`, strict errors, fresh macro dictionaries,
expansion and size limits constrain model input; unsupported formulas retain
text and produce a visible status. CSP continues to prohibit inline scripts,
inline style elements, eval, remote fonts, remote images and remote scripts.
The existing inline-style-attribute exception is retained for GLightbox and
KaTeX computed geometry; no broader CSP exception was added.
