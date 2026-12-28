# Contributing to OnSpec

Pull requests are welcome: code, fixes, and hardware profiles.

## Before you open a pull request

- `python3 -m unittest discover -s tests -t .` passes.
- `bin/onspec profiles validate` passes.
- A new profile sits at the path its id gives it, such as `profiles/device/usb/27c6/6594.toml`
  or `profiles/gpu/pci/8086/a721.toml`. `bin/onspec profiles validate` names the path when a file
  is somewhere else, and draft pull requests from hardware submissions place it for you.
- Every profile fact has a source: a spec sheet, manual or support page link
  for a maker's claim, or your snapshot for something you observed.
- No serial numbers, MAC addresses, UUIDs, hostnames or usernames anywhere,
  including test fixtures (use `onspec snapshot`, which removes them). The one exception is a
  UEFI capsule's firmware class GUID: it names a model, not a computer, and fwupd and LVFS use
  it to find the model's firmware, so `onspec snapshot` keeps it.
- New behaviour comes with a test.

## Contributor agreement

OnSpec is published under PolyForm Noncommercial 1.0.0, and Gig Economy
offers separate commercial licences. So that every contribution can be used
the same way, and no one has to sort out ownership later, each contribution
is made on these terms. They cover pull requests (code, profiles and
documentation). By opening a pull request you agree that:

1. Your contribution is published under PolyForm Noncommercial 1.0.0, like
   the rest of OnSpec.
2. You assign the copyright in your contribution to the owner of OnSpec,
   who publishes it as Gig Economy, and to their successors and assigns
   (including any company later formed to hold OnSpec). Where an assignment
   isn't possible, you grant them a perpetual, worldwide, irrevocable,
   royalty-free licence to use, change, sublicense and relicense it,
   commercially included. The assignment and this licence are irrevocable:
   a contribution can't be taken back.
3. You keep the right to use your own contribution yourself, for any
   purpose, commercially included: the owner grants you back a perpetual,
   worldwide, non-exclusive, royalty-free licence to it. This covers what you
   wrote, not the rest of OnSpec.
4. The contribution is your own work, or you have the right to submit it on
   these terms, and it doesn't knowingly include anyone else's code under
   other terms.
5. Gig Economy doesn't have to accept or use your contribution, and owes you
   no payment for it, now or later.
6. As far as the law allows, you waive any moral rights in it (such as the
   right to be named or to object to changes); Gig Economy may credit you,
   and may remove a credit you ask to have removed.
7. Facts about hardware (versions, settings, measurements) may be used by
   anyone.

Write "I agree to the OnSpec contributor agreement" in your pull request's
description. A pull request without it can't be merged.

## Hardware submissions

Hardware submissions (Share Spec in OnSpec's panel, its automatic sharing,
the hardware issue form, which `onspec submit` fills in for you, or a
snapshot you attach to an issue) are released to the public domain under
CC0 1.0 (https://creativecommons.org/publicdomain/zero/1.0/): hardware facts
belong to everyone, and anyone may use what you send, including your notes.
Snapshots you send may become test fixtures. The Share Spec page says so
above its Send button, automatic sharing's one-time notice says so before
anything is sent, and the issue form has a required box for it.
`onspec submit` itself sends nothing: only the panel sends.

This agreement is a draft and will be reviewed by a lawyer; if it changes,
you'll be asked to agree again before your next pull request is merged.

## Where updates come from

When a firmware row says **Not checked** or **Check by hand**, its **Suggest a source** button
opens the update-source form with the part filled in. Tell us where its newest firmware is
published, or how it updates. Only official sources count:

- the maker's own site: a support, download or release-notes page;
- the maker's own code repository;
- a Linux distribution's packages: the Arch repositories or the AUR;
- fwupd's catalog (LVFS).

Forums, resellers and download mirrors can help us look, but they can't be the source. Like
hardware submissions, these suggestions are released to the public domain (CC0 1.0). A
maintainer checks each one before it goes into a profile. Where the page shows the version in
a form a robot can read, the profile gets a watch recipe, and the daily watch keeps it
current. When every version it finds is plainly newer (dotted numbers, as many parts as before)
and the only one its page shows, the robot runs the tests and merges it on main itself.
Anything else, a page listing several versions, or only checked dates, is a pull request for a
maintainer.

When Linux can't read a part's installed firmware, its profile can say where it comes from with
`[facts.installed_version_from]`: `"usb-release"` (the USB release number is the firmware
version), `"midi-identity"` or `"midi-identity-reversed"` (the four version bytes of MIDI's
identity reply, as sent or last to first). OnSpec asks a device over MIDI only when its profile
says so. A new way of reading needs a standard, read-only query and a source for how its answer
reads.

## Makers' model lists

The makers' own lists of model names are in
[OnSpec-models](https://github.com/gigeconomystudio/OnSpec-models), with the tools that write them:
one name-only profile per model. They are published in the database with everything in `profiles/`,
and a computer fetches only its own. They stay out of this repository because the plugin never
reads them, and out of `profiles/` because the plugin reads all of that folder on every check. To
add ratings to a listed model, add a profile at the same path under `profiles/` here.
