# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Put `onspec` on PATH: a link in ~/.local/bin to this copy's bin/onspec.

The panel runs `onspec link` when it loads. A link that already points at an OnSpec
(this one, an older copy, or one since removed) is updated; anything else named
onspec there belongs to someone else and is left alone."""
import os


def _ours(path):
    """A link to some OnSpec's bin/onspec, even one that no longer exists."""
    if not os.path.islink(path):
        return False
    target = os.readlink(path)
    return target.endswith(os.path.join("bin", "onspec")) and "onspec" in os.path.dirname(os.path.dirname(target))


def link_command(target, bin_dir=os.path.join(os.path.expanduser("~"), ".local", "bin")):
    """"linked", "already" or "skipped"."""
    link = os.path.join(bin_dir, "onspec")
    if os.path.islink(link) and os.readlink(link) == target:
        return "already"
    if os.path.lexists(link) and not _ours(link):
        return "skipped"
    os.makedirs(bin_dir, exist_ok=True)
    tmp = link + ".new"
    if os.path.lexists(tmp):
        os.remove(tmp)
    os.symlink(target, tmp)
    os.replace(tmp, link)
    return "linked"
