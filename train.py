import argparse
import os
import shutil
import uuid
from datetime import datetime
from pathlib import Path

import torch
from ultralytics import YOLO

ROOT = Path(__file__).resolve().parent


def pick_device(requested):
    if requested:
        return requested
    if torch.cuda.is_available():
        print(f"[INFO] Training on GPU: {torch.cuda.get_device_name(0)}")
        return "0"
    print("[WARN] No CUDA GPU available to PyTorch, so training on CPU, which is much slower.")
    print("[WARN] If you have an NVIDIA GPU, run install_gpu.bat first.")
    return "cpu"


def reserve(path):
    """Create an empty file at path, or at path with a number added if that is taken. Returns its path."""
    candidate, number = path, 1
    while True:
        try:
            candidate.touch(exist_ok=False)
            return candidate
        except FileExistsError:
            number += 1
            candidate = path.with_name(f"{path.stem}_{number}{path.suffix}")


def temporary(target):
    """A path beside target that nothing else will ever use, so another install can't take or delete the file."""
    return target.with_name(f"{target.stem}.{uuid.uuid4().hex}.partial{target.suffix}")  # YOLO needs the real suffix


def back_up(target):
    """Copy target to a dated name beside it and return that path."""
    copy = temporary(target)
    try:
        shutil.copy2(target, copy)
        backup = reserve(target.with_name(f"{target.stem}_{datetime.now():%Y%m%d_%H%M%S}{target.suffix}"))
        try:
            os.replace(copy, backup)
        except BaseException:
            if copy.exists():  # not moved, so backup is still the empty placeholder
                backup.unlink(missing_ok=True)
            raise
    finally:
        copy.unlink(missing_ok=True)
    return backup


def install_weights(best, target):
    """Put the new model in place, keeping any previous one as a dated backup.

    Copies go to a temporary name first, so an interruption never leaves target missing or incomplete.
    Files never collide, but if two installs overlap, a model that is active only between them may not be backed up.
    """
    target.parent.mkdir(exist_ok=True)
    staged = temporary(target)
    try:
        shutil.copy2(best, staged)
        try:
            YOLO(str(staged))
        except Exception as error:
            raise SystemExit(f"The copy of {best} can't be loaded ({error!r}), so {target} was not changed.") from error
        if target.exists():
            print(f"[INFO] Previous model kept as {back_up(target)}")
        os.replace(staged, target)
    finally:
        staged.unlink(missing_ok=True)
    print(f"[INFO] Training complete. Installed {target}")


def score(path, data, device):
    """Return the model's mAP50 on the validation images, at the image size it was trained with."""
    return float(YOLO(str(path)).val(data=str(data), split="val", device=device, plots=False).box.map50)


def should_install(best, target, data, device, ask=input):
    """Compare the new model with the installed one, and ask before replacing it with a worse one."""
    if not target.exists():
        return True
    try:
        if YOLO(str(target)).names != YOLO(str(best)).names:
            print("[WARN] The installed model has other classes, so the two can't be compared.")
            return True
        old, new = score(target, data, device), score(best, data, device)
    except Exception as error:
        print(f"[WARN] The new model couldn't be compared with the installed one ({error!r}).")
        return True
    print(f"[INFO] mAP50 on the validation images: installed model {old:.3f}, new model {new:.3f}")
    if new >= old:
        return True
    print("[WARN] The new model scores worse. If the installed one was trained on some of these images, its score "
          "is too high.")
    try:
        return ask("Install the new model anyway? [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:  # nobody there to answer
        return False


def main():
    parser = argparse.ArgumentParser(description="Train the detector on dataset/data.yaml")
    parser.add_argument("--data", default=str(ROOT / "dataset" / "data.yaml"))
    parser.add_argument("--model", default="yolo11n.pt", help="base model, e.g. yolo11s.pt for small objects")
    parser.add_argument("--epochs", type=int, default=50)
    parser.add_argument("--imgsz", type=int, default=960, help="lower this for more FPS; small enemies need a high value")
    parser.add_argument("--batch", type=int, default=8, help="lower this if the GPU runs out of memory")
    parser.add_argument("--device", default="", help="e.g. 0 or cpu (default: GPU if available)")
    args = parser.parse_args()

    if not Path(args.data).exists():
        raise SystemExit(f"{args.data} not found. See Step 4 of INSTRUCTIONS.md to build a dataset.")

    model, device, target = YOLO(args.model), pick_device(args.device), ROOT / "weights" / "best.pt"
    model.train(data=args.data, epochs=args.epochs, imgsz=args.imgsz, batch=args.batch,
                device=device)
    best = Path(model.trainer.best)
    if should_install(best, target, args.data, device):
        install_weights(best, target)
    else:
        print(f"[INFO] Kept the installed model. The new one is {best}")


if __name__ == "__main__":
    main()
