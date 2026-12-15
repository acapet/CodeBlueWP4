#!/bin/bash
#SBATCH --job-name=CB4_ExtDay2
#SBATCH --time=01:00:00
#SBATCH --ntasks=1
#SBATCH --qos=np

set -euo pipefail

MOD=coherens
YEAR=2011
SCENARIO=BASE

module load conda
source "$(conda info --base)/etc/profile.d/conda.sh"
conda activate codeblueWP4

# FOR DAILY
#python3 Extract_2Dlayers.py -v $MOD $YEAR $SCENARIO

# FOR MONTHLY
python3 Extract_2Dlayers.py -v $MOD $YEAR $SCENARIO --freq monthly


