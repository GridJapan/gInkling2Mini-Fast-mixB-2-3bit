@echo off
rem Quantize Inkling 2 Mini Unbound (BF16) to the mixB recipe with inkling-fast's llama-quantize.
rem Edit the 3 paths below for your PC. %W%\src must contain the BF16 GGUF and imatrix.gguf (README).
set "CUDA=D:\build\cuda\12.9"
set "BIN=D:\build\llama.cpp-inkling-fast\build\bin"
set "W=D:\models\inkling-mixB"

set "PATH=%CUDA%\bin;%BIN%;%PATH%"
echo [%date% %time%] quantize start
"%BIN%\llama-quantize.exe" --pad-exps --imatrix "%W%\src\imatrix.gguf" --token-embedding-type q8_0 --output-tensor-type q6_k --tensor-type "blk\.(22|23)\.ffn_.*_exps=iq4_nl" --tensor-type "blk\.(6|7|8|9|10|11|12|13|14|15|16|17)\.ffn_.*_exps=iq3_xxs" --tensor-type "blk\.(18|19|20|21)\.ffn_down_exps=iq3_xxs" --tensor-type "ffn_.*_exps=iq2_s" "%W%\src\nokeepai_Inkling-2-Mini-Unbound-bf16.gguf" "%W%\Inkling-2-Mini-Unbound-mixB.gguf" Q6_K %NUMBER_OF_PROCESSORS%
echo [%date% %time%] quantize exit %ERRORLEVEL%
