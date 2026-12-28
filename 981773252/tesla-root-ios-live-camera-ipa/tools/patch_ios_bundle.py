#!/usr/bin/env python3
"""Generate the patched Hermes v96 main.jsbundle for Tesla iOS 4.63.5 (CN live camera).

Whole-function replacements with LoadConstTrue; Ret:
  capableShowingWebcam       #101747 @0x03b88a38 (101 B) -> always true
  shouldShowVehicleCameraRow #115031 @0x03d78936 ( 77 B) -> always true
  isWebcamAvailable          #32311 @0x0322073d ( 34 B) -> always true
  canShowWebcam (cameras screen) #141923 @0x041da581 (170 B) -> always true
    (skips showPrompts / isUsingStaticVehicleData / hermesConnected gates)

Plus 5 conditional jumps inside VehicleCTARow (#112734 @0x3d2c4e7), changed from
JmpFalse (0x92, [Addr8, Reg8]) to Jmp (0x8e, [Addr8]) + one Unreachable byte, so
those server-driven account/banner rows always stay null and get filtered out:
  idx6  VehicleChargingBalanceRow       fn+0x109a
  idx29 DismissableSecureYourAccountRow fn+0x17cb
  idx30 FinancingOverduePayment          fn+0x180d
  idx31 FinancingLeaseReturnBanner       fn+0x1837
  idx32 FinancingIDVerificationBanner   fn+0x1866
Byte length and all relative jump targets are preserved.

Finally recompute the trailing 20-byte SHA1 = sha1(file[:-20]).
"""
import hashlib
import sys

TRUE_RET = bytes.fromhex("78005c00")  # LoadConstTrue r0; Ret r0

TARGETS = [
    ("capableShowingWebcam", 0x03B88A38, 101),
    ("shouldShowVehicleCameraRow", 0x03D78936, 77),
    ("isWebcamAvailable", 0x0322073D, 34),
    ("canShowWebcam (cameras screen)", 0x041DA581, 170),
]

CTA_BASE = 0x03D2C4E7
BANNERS = [
    ("VehicleChargingBalanceRow", 0x109A),
    ("DismissableSecureYourAccountRow", 0x17CB),
    ("FinancingOverduePayment", 0x180D),
    ("FinancingLeaseReturnBanner", 0x1837),
    ("FinancingIDVerificationBanner", 0x1866),
]


def main(src, dst):
    d = bytearray(open(src, "rb").read())
    assert len(d) == 130755079, len(d)
    assert hashlib.sha1(bytes(d[:-20])).digest() == bytes(d[-20:]), "source SHA1 invalid"
    for name, off, size in TARGETS:
        print(f"{name:30s} @0x{off:08x} {size:4d}B  old={bytes(d[off:off+8]).hex(' ')}")
        body = TRUE_RET + b"\x00" * (size - len(TRUE_RET))
        d[off:off + size] = body
    for name, rel in BANNERS:
        off = CTA_BASE + rel
        old = bytes(d[off:off + 3])
        assert old[0] == 0x92 and old[1] >= 3, (name, old.hex(" "))
        new = bytes([0x8E, old[1], 0x00])  # Jmp <same Addr8>; Unreachable (never reached)
        d[off:off + 3] = new
        print(f"{name:34s} @0x{off:08x}  {old.hex(' ')} -> {new.hex(' ')}")
    d[-20:] = hashlib.sha1(bytes(d[:-20])).digest()
    open(dst, "wb").write(d)
    print("wrote", dst, len(d), "md5", hashlib.md5(d).hexdigest())
    print("sha1(self)", hashlib.sha1(d).hexdigest())


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
