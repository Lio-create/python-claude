import subprocess
import time
import os
import urllib.request

VM_NAME      = "AUG-NB1"
SHARE_PATH   = os.path.expanduser("~/Schreibtisch/Share/VM")
VBOXMANAGE   = "/usr/bin/VBoxManage"
SCRIPT_NAME  = "auto_fehler.ps1"
TRIGGER_NAME = "run_trigger.txt"
SHARE_NAME   = "VMShare"

GUEST_ADDITIONS_LOCAL = "/usr/share/virtualbox/VBoxGuestAdditions.iso"
GUEST_ADDITIONS_DOWNLOAD = os.path.expanduser("~/VBoxGuestAdditions.iso")

VM_DEFAULTS = {
    "memory_mb": 4096,
    "cpus": 2,
    "vram_mb": 128,
    "disk_gb": 60,
    "os_type": "Windows11_64",
}


def get_guest_additions_iso():
    """Gibt Pfad zur Guest Additions ISO zurueck, laedt sie bei Bedarf herunter."""
    if os.path.isfile(GUEST_ADDITIONS_LOCAL):
        print(f"[OK] Guest Additions gefunden: {GUEST_ADDITIONS_LOCAL}")
        return GUEST_ADDITIONS_LOCAL

    if os.path.isfile(GUEST_ADDITIONS_DOWNLOAD):
        print(f"[OK] Guest Additions bereits heruntergeladen: {GUEST_ADDITIONS_DOWNLOAD}")
        return GUEST_ADDITIONS_DOWNLOAD

    print("[>>] Guest Additions ISO nicht gefunden, lade herunter...")
    try:
        # VirtualBox-Version ermitteln
        result = subprocess.run([VBOXMANAGE, "--version"], capture_output=True, text=True)
        version = result.stdout.strip().split("r")[0]  # z.B. "7.0.14"
        url = f"https://download.virtualbox.org/virtualbox/{version}/VBoxGuestAdditions_{version}.iso"
        print(f"[>>] Download: {url}")
        urllib.request.urlretrieve(url, GUEST_ADDITIONS_DOWNLOAD)
        print(f"[OK] Guest Additions heruntergeladen: {GUEST_ADDITIONS_DOWNLOAD}")
        return GUEST_ADDITIONS_DOWNLOAD
    except Exception as e:
        print(f"[WARN] Guest Additions Download fehlgeschlagen: {e}")
        return None


def run(cmd, check=True, timeout=60):
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if check and result.returncode != 0:
            raise Exception(result.stderr.strip() or result.stdout.strip())
        return result.stdout.strip()
    except subprocess.TimeoutExpired:
        raise Exception(f"Timeout nach {timeout}s")


def vm_exists(name=VM_NAME):
    out = run([VBOXMANAGE, "list", "vms"], check=False)
    return f'"{name}"' in out


def vm_status(name=VM_NAME):
    out = run([VBOXMANAGE, "showvminfo", name, "--machinereadable"], check=False)
    for line in out.splitlines():
        if line.startswith("VMState="):
            return line.split("=")[1].strip('"')
    return "unknown"


def vm_info(name=VM_NAME):
    """Gibt dict mit VM-Infos zurueck."""
    exists = vm_exists(name)
    if not exists:
        return {"exists": False, "status": "not_found"}
    status = vm_status(name)
    out = run([VBOXMANAGE, "showvminfo", name, "--machinereadable"], check=False)
    info = {"exists": True, "status": status}
    for line in out.splitlines():
        if "=" in line:
            k, _, v = line.partition("=")
            info[k.lower()] = v.strip('"')
    return info


def vm_create(
    name=VM_NAME,
    iso_path=None,
    memory_mb=None,
    cpus=None,
    vram_mb=None,
    disk_gb=None,
    os_type=None,
):
    """Erstellt eine neue VirtualBox-VM fuer Windows 11 Trainingsszenarien."""
    memory_mb = memory_mb or VM_DEFAULTS["memory_mb"]
    cpus      = cpus      or VM_DEFAULTS["cpus"]
    vram_mb   = vram_mb   or VM_DEFAULTS["vram_mb"]
    disk_gb   = disk_gb   or VM_DEFAULTS["disk_gb"]
    os_type   = os_type   or VM_DEFAULTS["os_type"]

    steps = []

    # 1. VM registrieren
    print(f"[>>] VM '{name}' erstellen...")
    run([VBOXMANAGE, "createvm", "--name", name, "--ostype", os_type, "--register"])
    steps.append("VM registriert")

    # 2. Hardware konfigurieren
    print("[>>] Hardware konfigurieren...")
    run([
        VBOXMANAGE, "modifyvm", name,
        "--memory", str(memory_mb),
        "--cpus", str(cpus),
        "--vram", str(vram_mb),
        "--graphicscontroller", "vmsvga",
        "--audio-driver", "default",
        "--nic1", "nat",
        "--boot1", "dvd",
        "--boot2", "disk",
        "--boot3", "none",
        "--firmware", "efi64",
    ])
    steps.append(f"Hardware: {memory_mb}MB RAM, {cpus} CPUs, {vram_mb}MB VRAM")

    # 3. Storage Controller hinzufuegen
    print("[>>] Storage Controller einrichten...")
    run([VBOXMANAGE, "storagectl", name, "--name", "SATA", "--add", "sata", "--controller", "IntelAhci", "--portcount", "4"])
    steps.append("SATA Controller erstellt")

    # 4. Virtuelle Festplatte erstellen und anhaengen
    vm_dir = os.path.expanduser(f"~/VirtualBox VMs/{name}")
    os.makedirs(vm_dir, exist_ok=True)
    vdi_path = os.path.join(vm_dir, f"{name}.vdi")
    disk_mb = disk_gb * 1024
    print(f"[>>] Festplatte erstellen ({disk_gb}GB)...")
    run([VBOXMANAGE, "createmedium", "disk", "--filename", vdi_path, "--size", str(disk_mb), "--format", "VDI"], timeout=120)
    run([VBOXMANAGE, "storageattach", name, "--storagectl", "SATA", "--port", "0", "--device", "0", "--type", "hdd", "--medium", vdi_path])
    steps.append(f"Festplatte: {disk_gb}GB VDI")

    # 5. ISO einlegen (optional)
    if iso_path and os.path.isfile(iso_path):
        print(f"[>>] ISO einlegen: {iso_path}")
        run([VBOXMANAGE, "storageattach", name, "--storagectl", "SATA", "--port", "1", "--device", "0", "--type", "dvddrive", "--medium", iso_path])
        steps.append(f"ISO: {os.path.basename(iso_path)}")
    else:
        run([VBOXMANAGE, "storageattach", name, "--storagectl", "SATA", "--port", "1", "--device", "0", "--type", "dvddrive", "--medium", "emptydrive"])
        if iso_path:
            steps.append("ISO nicht gefunden - leeres Laufwerk eingelegt")
        else:
            steps.append("Leeres DVD-Laufwerk eingelegt")

    # 6. Guest Additions ISO einlegen
    ga_iso = get_guest_additions_iso()
    if ga_iso:
        run([VBOXMANAGE, "storageattach", name, "--storagectl", "SATA", "--port", "2", "--device", "0", "--type", "dvddrive", "--medium", ga_iso])
        steps.append(f"Guest Additions ISO eingelegt: {os.path.basename(ga_iso)}")
    else:
        steps.append("Guest Additions ISO nicht verfuegbar (kein Internet?)")

    # 7. Shared Folder einrichten
    os.makedirs(SHARE_PATH, exist_ok=True)
    print(f"[>>] Shared Folder einrichten: {SHARE_PATH}")
    run([VBOXMANAGE, "sharedfolder", "add", name, "--name", SHARE_NAME, "--hostpath", SHARE_PATH, "--automount", "--auto-mount-point", "Z:"])
    steps.append(f"Shared Folder: {SHARE_NAME} -> {SHARE_PATH}")

    # 8. Clipboard + Drag&Drop aktivieren
    run([VBOXMANAGE, "modifyvm", name, "--clipboard-mode", "bidirectional", "--drag-and-drop", "bidirectional"])
    steps.append("Clipboard & Drag-and-Drop aktiviert")

    print(f"[OK] VM '{name}' erfolgreich erstellt")
    return steps


def ensure_vm_exists(name=VM_NAME, **create_kwargs):
    """Erstellt VM automatisch wenn sie noch nicht existiert."""
    if vm_exists(name):
        return False, "VM bereits vorhanden"
    steps = vm_create(name, **create_kwargs)
    return True, steps


def vm_start(name=VM_NAME):
    status = vm_status(name)
    if status == "running":
        print("[OK] VM laeuft bereits")
        return False
    print("[>>] VM starten...")
    run([VBOXMANAGE, "startvm", name, "--type", "gui"], timeout=30)
    print("[>>] Warte 60s bis Windows hochgefahren ist...")
    time.sleep(60)
    print("[OK] VM gestartet")
    return True


def vm_snapshot_restore(snapshot_name="Sauber", name=VM_NAME):
    status = vm_status(name)
    if status == "running":
        print("[>>] VM stoppen...")
        run([VBOXMANAGE, "controlvm", name, "poweroff"], timeout=15)
        time.sleep(3)
    print(f"[>>] Snapshot '{snapshot_name}' wiederherstellen...")
    run([VBOXMANAGE, "snapshot", name, "restore", snapshot_name], timeout=30)
    print("[OK] Snapshot wiederhergestellt")


def write_script(powershell_code: str):
    os.makedirs(SHARE_PATH, exist_ok=True)

    ps_path = os.path.join(SHARE_PATH, SCRIPT_NAME)
    with open(ps_path, "w", encoding="utf-8") as f:
        f.write("Set-ExecutionPolicy Bypass -Scope Process -Force\n")
        f.write(powershell_code)
        f.write(f'\nRemove-Item "\\\\VBOXSVR\\{SHARE_NAME}\\{TRIGGER_NAME}" -Force -ErrorAction SilentlyContinue\n')
    print(f"[OK] Skript gespeichert: {ps_path}")

    trigger_path = os.path.join(SHARE_PATH, TRIGGER_NAME)
    with open(trigger_path, "w") as f:
        f.write("run")
    print(f"[OK] Trigger gespeichert: {trigger_path}")

    bat_path = os.path.join(SHARE_PATH, "launcher.bat")
    with open(bat_path, "w") as f:
        f.write(f'@echo off\n')
        f.write(f'if exist "\\\\VBOXSVR\\{SHARE_NAME}\\{TRIGGER_NAME}" (\n')
        f.write(f'    powershell.exe -ExecutionPolicy Bypass -File "\\\\VBOXSVR\\{SHARE_NAME}\\{SCRIPT_NAME}"\n')
        f.write(f')\n')
    print(f"[OK] Launcher gespeichert: {bat_path}")


def prepare_vm(powershell_code: str, restore_snapshot=False, snapshot_name="Sauber"):
    try:
        # VM automatisch erstellen falls nicht vorhanden
        created, result = ensure_vm_exists()
        if created:
            print(f"[INFO] VM wurde automatisch erstellt: {result}")

        if restore_snapshot:
            vm_snapshot_restore(snapshot_name)

        write_script(powershell_code)

        vm_start()

        return {
            "ok": True,
            "vm_created": created,
            "message": "VM gestartet. Fuehre jetzt in der VM einmalig den Autostart ein (siehe Anleitung) oder starte das Skript manuell.",
            "manual_command": f'powershell.exe -ExecutionPolicy Bypass -File "\\\\VBOXSVR\\{SHARE_NAME}\\{SCRIPT_NAME}"',
            "share_path": f"\\\\VBOXSVR\\{SHARE_NAME}\\{SCRIPT_NAME}"
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}
