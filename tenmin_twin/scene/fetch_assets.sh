#!/usr/bin/env bash
# Download the SO-101 arm meshes this scene needs from the upstream SO-ARM100 repository
# (TheRobotStudio, Apache-2.0), pinned to one commit and checked byte-for-byte.
# They are the same files Cyberwave's cw_export_mujoco_scene produced for this environment,
# so the repo does not redistribute them.
#   ./tenmin_twin/scene/fetch_assets.sh
set -euo pipefail
cd "$(dirname "$0")"
COMMIT=141aea7bcac2744d92998e30268c413202a56f96
BASE="https://raw.githubusercontent.com/TheRobotStudio/SO-ARM100/$COMMIT/Simulation/SO101/assets"
mkdir -p assets

while read -r sha file; do
  [ -z "$file" ] && continue
  dest="assets/$file"
  if [ -f "$dest" ] && [ "$(shasum -a 256 "$dest" | cut -d' ' -f1)" = "$sha" ]; then
    echo "ok      $file"; continue
  fi
  curl -fsSL "$BASE/$file" -o "$dest.part"
  got=$(shasum -a 256 "$dest.part" | cut -d' ' -f1)
  if [ "$got" != "$sha" ]; then
    rm -f "$dest.part"; echo "FAILED  $file: checksum mismatch ($got)" >&2; exit 1
  fi
  mv "$dest.part" "$dest"; echo "fetched $file"
done <<'EOF'
8cd2f241037ea377af1191fffe0dd9d9006beea6dcc48543660ed41647072424 base_motor_holder_so101_v1.stl
bb12b7026575e1f70ccc7240051f9d943553bf34e5128537de6cd86fae33924d base_so101_v2.stl
31242ae6fb59d8b15c66617b88ad8e9bded62d57c35d11c0c43a70d2f4caa95b motor_holder_so101_base_v1.stl
887f92e6013cb64ea3a1ab8675e92da1e0beacfd5e001f972523540545e08011 motor_holder_so101_wrist_v1.stl
785a9dded2f474bc1d869e0d3dae398a3dcd9c0c345640040472210d2861fa9d moving_jaw_so101_v1.stl
9be900cc2a2bf718102841ef82ef8d2873842427648092c8ed2ca1e2ef4ffa34 rotation_pitch_so101_v1.stl
75ef3781b752e4065891aea855e34dc161a38a549549cd0970cedd07eae6f887 sts3215_03a_no_horn_v1.stl
a37c871fb502483ab96c256baf457d36f2e97afc9205313d9c5ab275ef941cd0 sts3215_03a_v1.stl
d01d1f2de365651dcad9d6669e94ff87ff7652b5bb2d10752a66a456a86dbc71 under_arm_so101_v1.stl
475056e03a17e71919b82fd88ab9a0b898ab50164f2a7943652a6b2941bb2d4f upper_arm_so101_v1.stl
e197e24005a07d01bbc06a8c42311664eaeda415bf859f68fa247884d0f1a6e9 waveshare_mounting_plate_so101_v2.stl
4b17b410a12d64ec39554abc3e8054d8a97384b2dc4a8d95a5ecb2a93670f5f4 wrist_roll_follower_so101_v1.stl
6c7ec5525b4d8b9e397a30ab4bb0037156a5d5f38a4adf2c7d943d6c56eda5ae wrist_roll_pitch_so101_v2.stl
EOF
echo "All 13 SO-101 meshes present and verified."
