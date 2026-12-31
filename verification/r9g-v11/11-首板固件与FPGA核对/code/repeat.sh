set -eu
source code/prepare.sh
bash code/buildbench.sh benchA >logs/benchA.log 2>&1
bash code/buildbench.sh benchB >logs/benchB.log 2>&1
python -B code/verify_image.py benchA benchB >logs/identity.log 2>&1
arm-none-eabi-size benchA/zephyr/zephyr.elf >logs/size.txt
arm-none-eabi-readelf -l benchA/zephyr/zephyr.elf >logs/segments.txt
cp benchA/zephyr/.config logs/bench.config
cp benchA/zephyr/zephyr.dts logs/bench.dts
cd results;sha256sum -c SHA256SUMS.txt;echo OK