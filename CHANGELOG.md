# Changelog

What changed in each version of OnSpec.

## 0.6.3 (2026-12-28)

- A USB sound device whose firmware version isn't read yet shows no version on the Sound page.
  0.6.2 showed its USB release number there, which is not its firmware's version.

## 0.6.2 (2026-12-28)

- A USB sound device is listed once, on the Sound page, with its name and version. It was also
  listed under Devices.
- A server board's remote-management display chip (ASPEED) is listed under Devices. It was shown as
  a graphics card, with graphics rows that didn't apply to it.

## 0.6.1 (2026-12-27)

- The makers' lists of model names moved to their own repository,
  [OnSpec-models](https://github.com/gigeconomystudio/OnSpec-models). The plugin never read them: they
  reach a computer through the database, as before. The plugin is 2,559 files smaller to install.

## 0.6.0 (2026-12-27)

- First release.
