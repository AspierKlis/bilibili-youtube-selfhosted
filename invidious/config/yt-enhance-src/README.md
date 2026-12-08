# YouTube enhancement source layout

`yt-enhance.js` is the generated browser bundle served by Nginx. Edit the numbered source fragments in this directory, then run `../build-yt-enhance.sh` from the `config` directory before reloading Nginx.

The fragments are concatenated in lexical order inside one IIFE. They share the existing private runtime state, so the split changes ownership and review boundaries without changing browser loading semantics.
