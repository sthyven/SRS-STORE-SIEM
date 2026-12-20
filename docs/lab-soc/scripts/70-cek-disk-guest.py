#!/usr/bin/env python3
"""70-cek-disk-guest.py — baca isi disk VM dari Windows (tanpa VMware Tools, tanpa boot).

Gunanya: memastikan apakah Ubuntu BENAR terpasang di disk, user apa yang ada,
dan apakah Wazuh sudah ada — padahal VMware Tools tidak jalan sehingga
`vmrun getGuestIPAddress` / `captureScreen` ditolak.

Cara pakai (Git Bash / PowerShell, Python 3.9+):
    python 70-cek-disk-guest.py info
    python 70-cek-disk-guest.py ls   /home
    python 70-cek-disk-guest.py cat  /etc/hostname
    python 70-cek-disk-guest.py cat  /etc/netplan/01-network-manager-all.yaml
    python 70-cek-disk-guest.py grep wazuh /var/lib/dpkg/status

Default disk: C:/Users/User/Documents/Virtual Machines/soc-siem/soc-siem.vmdk
Ganti dengan --vmdk <path> (monolithicSparse / twoGbMaxExtentSparse tidak didukung).

Hanya membaca. Tidak menulis apa pun ke VMDK.
"""
import argparse, struct, sys

DEFAULT_VMDK = r"C:/Users/User/Documents/Virtual Machines/soc-siem/soc-siem.vmdk"


class Vmdk:
    """monolithicSparse reader (KDMV). Nilai GTE adalah nomor sektor."""

    def __init__(self, path):
        self.f = open(path, "rb")
        hdr = self.f.read(512)
        if hdr[:4] != b"KDMV":
            raise SystemExit("bukan monolithicSparse (KDMV): %r" % hdr[:4])
        (version, flags, self.capacity, self.grain_size, desc_off, desc_size,
         self.gte_per_gt, rgd_off, self.gd_offset, over_head, unclean) = \
            struct.unpack_from("<IIQQQQIQQQB", hdr, 4)
        self.ngrains = self.capacity // self.grain_size
        self.ngt = (self.ngrains + self.gte_per_gt - 1) // self.gte_per_gt
        self.f.seek(self.gd_offset * 512)
        self.gd = struct.unpack("<%dI" % self.ngt, self.f.read(self.ngt * 4))
        self._cache = {}

    def _grain(self, gi):
        if gi in self._cache:
            return self._cache[gi]
        gt_i, gte_i = divmod(gi, self.gte_per_gt)
        data = b"\0" * (self.grain_size * 512)
        gtsec = self.gd[gt_i] if gt_i < len(self.gd) else 0
        if gtsec:
            self.f.seek(gtsec * 512 + gte_i * 4)
            g = struct.unpack("<I", self.f.read(4))[0]
            if g:
                self.f.seek(g * 512)
                data = self.f.read(self.grain_size * 512)
        if len(self._cache) > 3000:
            self._cache.clear()
        self._cache[gi] = data
        return data

    def read(self, lba, nbytes):
        out = bytearray()
        while nbytes > 0:
            gi, off = divmod(lba, self.grain_size)
            g = self._grain(gi)
            take = min(nbytes, (self.grain_size - off) * 512)
            out += g[off * 512: off * 512 + take]
            lba += take // 512
            nbytes -= take
        return bytes(out)


class Ext4:
    def __init__(self, vmdk, part_lba):
        self.v = vmdk
        self.base = part_lba
        sb = vmdk.read(part_lba + 2, 1024)
        if struct.unpack_from("<H", sb, 0x38)[0] != 0xEF53:
            raise SystemExit("partisi di LBA %d bukan ext2/3/4" % part_lba)
        self.bs = 1024 << struct.unpack_from("<I", sb, 0x18)[0]
        self.inode_size = struct.unpack_from("<H", sb, 0x58)[0]
        self.ipg = struct.unpack_from("<I", sb, 0x28)[0]
        self.desc_size = struct.unpack_from("<H", sb, 0xFE)[0] or 32
        self.blocks = struct.unpack_from("<I", sb, 0x04)[0]
        self.first_data_block = struct.unpack_from("<I", sb, 0x14)[0]

    def blk(self, blk, n=1):
        return self.v.read(self.base + blk * (self.bs // 512), n * self.bs)

    def _gd(self, gnum):
        off = gnum * self.desc_size
        gdt = self.first_data_block + 1 + off // self.bs
        d = self.blk(gdt)[off % self.bs: off % self.bs + self.desc_size]
        itbl = struct.unpack_from("<I", d, 0x08)[0]
        if self.desc_size > 32:
            itbl |= struct.unpack_from("<I", d, 0x28)[0] << 32
        return itbl

    def inode(self, ino):
        gnum, idx = divmod(ino - 1, self.ipg)
        off = idx * self.inode_size
        itbl = self._gd(gnum)
        return self.blk(itbl + off // self.bs, (off % self.bs + self.inode_size + self.bs - 1) // self.bs)[
            off % self.bs: off % self.bs + self.inode_size]

    @staticmethod
    def _parse(raw):
        mode, = struct.unpack_from("<H", raw, 0)
        size = struct.unpack_from("<I", raw, 4)[0] | (struct.unpack_from("<I", raw, 0x6C)[0] << 32)
        flags, = struct.unpack_from("<I", raw, 0x20)
        return mode, size, flags, raw[0x28:0x28 + 60]

    def _extents(self, node):
        out = []
        def walk(nd):
            magic, entries, _max, depth = struct.unpack_from("<HHHH", nd, 0)
            if magic != 0xF30A:
                return
            for i in range(entries):
                e = nd[12 + i * 12: 24 + i * 12]
                if depth == 0:
                    ee_block, ee_len, hi, lo = struct.unpack_from("<IHHI", e, 0)
                    if ee_len > 32768:
                        ee_len -= 32768
                    out.append((ee_block, ee_len, (hi << 32) | lo))
                else:
                    _ei, lo, hi = struct.unpack_from("<IIH", e, 0)
                    walk(self.blk((hi << 32) | lo))
        walk(node)
        return out

    def read_inode(self, ino):
        mode, size, flags, ib = self._parse(self.inode(ino))
        if (mode & 0xF000) == 0xA000 and size <= 60:      # symlink cepat
            return ib[:size]
        if flags & 0x80000:                                # extents
            data = bytearray()
            for _lb, ln, pb in sorted(self._extents(ib)):
                if pb < self.blocks:
                    data += self.blk(pb, ln)
            return bytes(data[:size])
        data = bytearray()                                 # 12 blok langsung
        for i in range(12):
            b = struct.unpack_from("<I", ib, i * 4)[0]
            data += self.blk(b) if 0 < b < self.blocks else b"\0" * self.bs
        return bytes(data[:size])

    def ls(self, ino):
        data = self.read_inode(ino)
        ents, p = {}, 0
        while p + 8 <= len(data):
            inum, rec_len, nlen, ftype = struct.unpack_from("<IHBB", data, p)
            if rec_len == 0:
                break
            name = data[p + 8: p + 8 + nlen].decode("utf-8", "replace")
            if inum:
                ents[name] = (inum, ftype)
            p += rec_len
        return ents

    def lookup(self, path):
        ino = 2
        for comp in [c for c in path.split("/") if c]:
            ents = self.ls(ino)
            if comp not in ents:
                return None
            ino = ents[comp][0]
        return ino

    def resolve(self, ino, depth=0):
        while depth < 8:
            mode = struct.unpack_from("<H", self.inode(ino), 0)[0]
            if (mode & 0xF000) != 0xA000:
                return ino
            t = self.read_inode(ino).decode("utf-8", "replace")
            ino = self.lookup(t) if t.startswith("/") else None
            if ino is None:
                return None
            depth += 1
        return ino

    def cat(self, path):
        ino = self.lookup(path)
        if ino is None:
            return None
        ino = self.resolve(ino)
        return None if ino is None else self.read_inode(ino)


def open_disk(vmdk_path):
    v = Vmdk(vmdk_path)
    gpt = v.read(1, 512)
    if gpt[:8] != b"EFI PART":
        raise SystemExit("MBR/GPT tidak dikenali (baca lba1: %r)" % gpt[:8])
    plba, nent, esize = struct.unpack_from("<QII", gpt, 72)
    raw = v.read(plba, nent * esize)
    for i in range(nent):
        e = raw[i * esize:(i + 1) * esize]
        if e[:16] == b"\0" * 16:
            continue
        first, last = struct.unpack_from("<QQ", e, 32)
        sb = v.read(first + 2, 1024)
        if struct.unpack_from("<H", sb, 0x38)[0] == 0xEF53:
            return v, Ext4(v, first), first, last
    raise SystemExit("tidak ada partisi ext4 di GPT")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vmdk", default=DEFAULT_VMDK)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info")
    p_ls = sub.add_parser("ls"); p_ls.add_argument("path")
    p_cat = sub.add_parser("cat"); p_cat.add_argument("path")
    p_grep = sub.add_parser("grep"); p_grep.add_argument("needle"); p_grep.add_argument("path")
    a = ap.parse_args()

    v, fs, first, last = open_disk(a.vmdk)
    if a.cmd == "info":
        print(f"disk: {a.vmdk}  kapasitas {v.capacity * 512 / 2**30:.1f} GiB")
        print(f"partisi ext4 (root): lba {first}..{last} ({(last - first + 1) * 512 / 2**30:.1f} GiB), block {fs.bs} B")
        for p in ["etc/hostname", "etc/issue"]:
            d = fs.cat(p)
            print(f"  {p}: {(d or b'<tidak ada>').decode(errors='replace').strip()}")
        pw = fs.cat("etc/passwd") or b""
        users = [l.split(":")[0] for l in pw.decode(errors="replace").splitlines()
                 if len(l.split(":")) > 2 and l.split(":")[2].isdigit() and 1000 <= int(l.split(":")[2]) < 60000]
        print("  user biasa (uid>=1000):", users)
        for p in ["var/ossec", "etc/wazuh-indexer", "etc/wazuh-dashboard"]:
            print(f"  {p}: {'ADA' if fs.lookup(p) else 'tidak ada'}")
        wtmp = fs.lookup("var/log/wtmp")
        if wtmp:
            mode, size, _f, _ib = fs._parse(fs.inode(wtmp))
            print(f"  var/log/wtmp: {size} byte -> {'ADA login' if size else 'kosong (sistem belum pernah di-boot)'}")
        else:
            print("  var/log/wtmp: tidak ada")
        jdir = fs.lookup("var/log/journal")
        jn = len([x for x in fs.ls(jdir) if x not in (".", "..")]) if jdir else 0
        print("  var/log/journal:", f"{jn} direktori machine-id" if jn else "kosong (belum pernah boot)")
        # penanda sesi live installer
        live = fs.lookup("rofs") is not None or fs.lookup("cdrom/.disk/info") is not None
        print("  penanda live session (/rofs atau /cdrom/.disk/info):", "ADA" if live else "tidak ada -> ini sistem terpasang")
    elif a.cmd == "ls":
        ino = fs.lookup(a.path)
        if ino is None:
            raise SystemExit("tidak ada: " + a.path)
        print("  ".join(sorted(fs.ls(ino).keys())))
    elif a.cmd == "cat":
        d = fs.cat(a.path)
        if d is None:
            raise SystemExit("tidak ada: " + a.path)
        sys.stdout.buffer.write(d)
    elif a.cmd == "grep":
        d = fs.cat(a.path)
        if d is None:
            raise SystemExit("tidak ada: " + a.path)
        for line in d.decode(errors="replace").splitlines():
            if a.needle.lower() in line.lower():
                print(line)


if __name__ == "__main__":
    main()
