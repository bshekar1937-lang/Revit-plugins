"""Build the MEP Tools installers from MEPTools.extension.

    python installer/build_installer.py

Creates in dist/:
  MEPTools-<version>.msi  per-user MSI -> %APPDATA%\\pyRevit\\Extensions
  MEPTools-<version>.zip  the extension + install.ps1 (no-MSI alternative)

The MSI is built with wixl (msitools) so it can be built on Linux or
Windows; on Windows the same .wxs also builds with WiX 3 (candle/light).
"""
import io
import os
import re
import subprocess
import sys
import uuid
import zipfile
from xml.sax.saxutils import quoteattr

VERSION = "1.0.0"
PRODUCT = "MEP Tools for pyRevit"
MANUFACTURER = "MEP Tools"
EXTENSION = "MEPTools.extension"
# Never change UpgradeCode: it lets a new version replace an old one.
UPGRADE_CODE = "{6F1F4C55-2C7E-4B8E-9C1A-3E2B7D5A9F10}"
NAMESPACE = uuid.UUID("0b6c9a52-5d7e-4f2a-9d8e-7c1b2a3f4e5d")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SOURCE = os.path.join(ROOT, EXTENSION)
DIST = os.path.join(ROOT, "dist")


def guid(text):
    return "{" + str(uuid.uuid5(NAMESPACE, text)).upper() + "}"


def ident(prefix, text):
    return prefix + uuid.uuid5(NAMESPACE, text).hex[:24]


SHORT_OK = re.compile(r"^[A-Za-z0-9_\-$~!#%&{}^]{1,8}(\.[A-Za-z0-9_\-$~!#%&{}^]{1,3})?$")


def fix_short_names(msi, workdir):
    """wixl writes long names only. MSI needs 'SHORT|long name' whenever a
    name is not a valid 8.3 name, so patch the Directory and File tables."""
    counter = [0]

    def short_long(name, extension=""):
        if name in (".", "SourceDir") or SHORT_OK.match(name):
            return name
        counter[0] += 1
        short = "MT%05d" % counter[0]
        if extension:
            short += "." + re.sub(r"[^A-Za-z0-9]", "", extension)[:3]
        return "%s|%s" % (short.upper(), name)

    for table, column in (("Directory", 2), ("File", 2)):
        idt = os.path.join(workdir, table + ".idt")
        text = subprocess.check_output(["msiinfo", "export", msi, table])
        rows = text.decode("utf-8").split("\r\n" if b"\r\n" in text else "\n")
        out = rows[:3]
        for row in rows[3:]:
            if not row:
                continue
            cells = row.split("\t")
            name = cells[column]
            if "|" not in name:
                ext = os.path.splitext(name)[1] if table == "File" else ""
                cells[column] = short_long(name, ext)
            out.append("\t".join(cells))
        with io.open(idt, "w", encoding="utf-8", newline="\r\n") as handle:
            handle.write(u"\n".join(out) + u"\n")
        subprocess.check_call(["msibuild", msi, "-i", idt])
        os.remove(idt)


def build_wxs():
    components = []
    lines = []

    def walk(folder, rel, indent):
        pad = "  " * indent
        for name in sorted(os.listdir(folder)):
            path = os.path.join(folder, name)
            relpath = os.path.join(rel, name) if rel else name
            if os.path.isdir(path):
                dir_id = ident("D", relpath)
                lines.append("%s<Directory Id=%s Name=%s>" % (pad, quoteattr(dir_id), quoteattr(name)))
                # Per-user component: HKCU key path + RemoveFolder for clean uninstall.
                comp_id = ident("C", relpath + "/dir")
                components.append(comp_id)
                lines.append("%s  <Component Id=%s Guid=%s>" % (pad, quoteattr(comp_id), quoteattr(guid(relpath + "/dir"))))
                lines.append("%s    <RemoveFolder Id=%s On=\"uninstall\"/>" % (pad, quoteattr(ident("R", relpath))))
                lines.append("%s    <RegistryValue Root=\"HKCU\" Key=\"Software\\MEPTools\\Folders\" Name=%s Type=\"integer\" Value=\"1\" KeyPath=\"yes\"/>" % (pad, quoteattr(dir_id)))
                lines.append("%s  </Component>" % pad)
                walk(path, relpath, indent + 1)
                lines.append("%s</Directory>" % pad)
            elif not name.endswith((".pyc", ".pyo")):
                comp_id = ident("C", relpath)
                components.append(comp_id)
                lines.append("%s<Component Id=%s Guid=%s>" % (pad, quoteattr(comp_id), quoteattr(guid(relpath))))
                lines.append("%s  <File Id=%s Name=%s Source=%s/>" % (pad, quoteattr(ident("F", relpath)), quoteattr(name), quoteattr(path)))
                lines.append("%s  <RegistryValue Root=\"HKCU\" Key=\"Software\\MEPTools\\Files\" Name=%s Type=\"integer\" Value=\"1\" KeyPath=\"yes\"/>" % (pad, quoteattr(ident("F", relpath))))
                lines.append("%s</Component>" % pad)

    walk(SOURCE, "", 6)
    refs = "\n".join("      <ComponentRef Id=%s/>" % quoteattr(c) for c in components)
    return u"""<?xml version="1.0" encoding="utf-8"?>
<Wix xmlns="http://schemas.microsoft.com/wix/2006/wi">
  <Product Id="*" Name="{product}" Language="1033" Version="{version}"
           Manufacturer="{manufacturer}" UpgradeCode="{upgrade}">
    <Package InstallerVersion="500" Compressed="yes" InstallScope="perUser"
             Description="{product} {version}"
             Comments="Revit MEP tools for pyRevit: Duplicate Panel Names, Uncircuited Fixtures, Panel Name from Room, Panel Dimensions, Cable Tray Auto Route."/>
    <MajorUpgrade DowngradeErrorMessage="A newer version of {product} is already installed."/>
    <Media Id="1" Cabinet="meptools.cab" EmbedCab="yes"/>
    <Property Id="ARPCOMMENTS" Value="Requires pyRevit. After installing, click pyRevit &gt; Reload in Revit."/>
    <Property Id="ARPNOMODIFY" Value="1"/>
    <Directory Id="TARGETDIR" Name="SourceDir">
      <Directory Id="AppDataFolder">
        <Directory Id="PyRevitDir" Name="pyRevit">
          <Directory Id="ExtensionsDir" Name="Extensions">
            <Directory Id="INSTALLDIR" Name="{extension}">
              <Component Id="CRootDirs" Guid="{rootguid}">
                <RemoveFolder Id="RemInstallDir" On="uninstall"/>
                <RegistryValue Root="HKCU" Key="Software\\MEPTools" Name="Version" Type="string" Value="{version}" KeyPath="yes"/>
              </Component>
{tree}
            </Directory>
          </Directory>
        </Directory>
      </Directory>
    </Directory>
    <Feature Id="Main" Title="{product}" Level="1">
      <ComponentRef Id="CRootDirs"/>
{refs}
    </Feature>
  </Product>
</Wix>
""".format(product=PRODUCT, version=VERSION, manufacturer=MANUFACTURER,
           upgrade=UPGRADE_CODE, extension=EXTENSION,
           rootguid=guid("root-dirs"), tree="\n".join(lines), refs=refs)


def build_msi():
    wxs = os.path.join(DIST, "MEPTools.wxs")
    msi = os.path.join(DIST, "MEPTools-%s.msi" % VERSION)
    with io.open(wxs, "w", encoding="utf-8") as handle:
        handle.write(build_wxs())
    subprocess.check_call(["wixl", "-o", msi, wxs])
    fix_short_names(msi, DIST)
    os.remove(wxs)
    return msi


def build_zip():
    path = os.path.join(DIST, "MEPTools-%s.zip" % VERSION)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for folder, _, names in os.walk(SOURCE):
            for name in sorted(names):
                if name.endswith((".pyc", ".pyo")):
                    continue
                full = os.path.join(folder, name)
                archive.write(full, os.path.relpath(full, ROOT))
        archive.write(os.path.join(HERE, "install.ps1"), "install.ps1")
        archive.write(os.path.join(HERE, "README.txt"), "README.txt")
    return path


if __name__ == "__main__":
    if not os.path.isdir(DIST):
        os.makedirs(DIST)
    print("zip:", build_zip())
    try:
        print("msi:", build_msi())
    except (OSError, subprocess.CalledProcessError) as error:
        sys.exit("MSI not built (is wixl / msitools installed?): %s" % error)
