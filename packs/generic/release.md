# Release checklist

Work down the list on the main branch. Run each check and note its result; do not tick a line from memory. Lines marked **Owner** are for the owner alone.

## Ready to release

- [ ] Every ticket is `done` or `dropped` and every milestone gate is approved.
- [ ] Every feature in `PRODUCT.md` works in the release build, or the owner has agreed to leave it out.
- [ ] No open questions are left in the specs.

## Build

- [ ] The gate commands pass on a fresh clone, using only the steps in the README.
- [ ] The version number is raised and the changes since the last release are written down.
- [ ] The release build is made from a clean checkout, and its commit id is noted.
- [ ] The build is installed and started the way a user would do it, on each platform it supports.

## Safe to publish

- [ ] There are no secrets, test accounts or debug settings in the build.
- [ ] Dependencies have no known serious security problems.
- [ ] Every dependency and asset has a licence that allows this use, and credits are included where they are asked for.
- [ ] The README covers installing, using and getting help.
- [ ] There is a written way to go back to the version before, or a note that this is the first.

## Sign-off

- [ ] **Owner:** try the release build and approve the release.
- [ ] **Owner:** tag, push and publish. The workflow never does this.
