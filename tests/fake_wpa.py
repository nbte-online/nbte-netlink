"""A stand-in for the unit's wpa_supplicant in the host tests: answers on a control socket like version 0.7.3 does.

    fake_wpa.py -i wcl0 -c wpa.conf [-D wext]

Its folder ($FAKE) gives the air and the password: `air` has a line "<level> <open|wpa2> <name in hex>" for each
network, `right` holds the accepted password. What it was asked goes to `wpa.log`.
"""
import os
import re
import socket
import sys

FAKE = os.environ.get("FAKE") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RSN = "30140100000fac040100000fac040100000fac020000"


def read(name):
    """The text of a file in the test folder."""
    try:
        with open(os.path.join(FAKE, name), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


class Supplicant:
    """The networks it was given and the answers to the commands."""

    def __init__(self):
        self.networks, self.count, self.selected, self.searched = {}, 0, None, False

    def bss(self, number):
        """One network of the air as the BSS command prints it; empty after the last one."""
        air = read("air").splitlines() if self.searched else []
        if number >= len(air):
            return ""
        level, lock, name = (air[number].split(" ") + [""])[:3]
        elements = "00%02x%s0104" % (len(name) // 2, name) + "82848b96" + (RSN if lock == "wpa2" else "")
        return "id=%d\nbssid=02:00:00:00:00:%02x\nfreq=2437\nlevel=%s\nie=%s\nflags=\nssid=____\n" % (
            number, number, level, elements)

    def joined(self):
        net = self.networks.get(self.selected, {})
        in_air = any(line.split(" ")[-1] == net.get("ssid") for line in read("air").splitlines())
        return in_air and net.get("psk") == '"%s"' % read("right").strip()

    def answer(self, text):
        """The reply to one command of the control socket."""
        word, _, rest = text.partition(" ")
        if word == "PING":
            return "PONG\n"
        if word == "SCAN":
            self.searched = True
        elif word == "BSS":
            return self.bss(int(rest))
        elif word == "ADD_NETWORK":
            self.networks[self.count] = {}
            self.count += 1
            return "%d\n" % (self.count - 1)
        elif word == "SET_NETWORK":
            number, name, value = rest.split(" ", 2)
            self.networks[int(number)][name] = value
        elif word == "SELECT_NETWORK":
            self.selected = int(rest)
        elif word == "REMOVE_NETWORK":
            if rest == "all":
                self.networks = {}
            else:
                self.networks.pop(int(rest), None)
        elif word == "STATUS":
            return "wpa_state=%s\n" % ("COMPLETED" if self.joined() else "SCANNING" if self.networks else "INACTIVE")
        elif word != "TERMINATE":
            return "UNKNOWN COMMAND\n"
        return "OK\n"


def main():
    args = sys.argv[1:]
    with open(args[args.index("-c") + 1], encoding="utf-8") as f:
        folder = re.search("^ctrl_interface=(.*)$", f.read(), re.M).group(1)
    path = os.path.join(folder, args[args.index("-i") + 1])
    server = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    server.bind(path)
    supplicant = Supplicant()
    with open(os.path.join(FAKE, "wpa.log"), "a", encoding="utf-8") as log:
        print(" ".join(args), file=log, flush=True)
        while True:
            data, peer = server.recvfrom(4096)
            text = data.decode()
            if not text.startswith(("PING", "BSS", "STATUS")):
                print(text, file=log, flush=True)
            server.sendto(supplicant.answer(text).encode(), peer)
            if text == "TERMINATE":
                break
    os.unlink(path)


if __name__ == "__main__":
    main()
