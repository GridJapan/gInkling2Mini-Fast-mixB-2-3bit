@echo off
set "PATH=U:\build\cuda\12.9\bin;%PATH%"
set LOOPS=6^|7^|8^|9^|10^|11^|12^|13^|14^|15^|16^|17
echo [%date% %time%] quantize start
U:\build\llama.cpp-inkling-fast\build\bin\llama-quantize.exe --pad-exps --imatrix "U:\models\inkling-mixB\src\imatrix.gguf" --token-embedding-type q8_0 --output-tensor-type q6_k --tensor-type "blk\.(22|23)\.ffn_.*_exps=iq4_nl" --tensor-type "blk\.(6|7|8|9|10|11|12|13|14|15|16|17)\.ffn_.*_exps=iq3_xxs" --tensor-type "blk\.(18|19|20|21)\.ffn_down_exps=iq3_xxs" --tensor-type "ffn_.*_exps=iq2_s" "U:\models\inkling-mixB\src\nokeepai_Inkling-2-Mini-Unbound-bf16.gguf" "U:\models\inkling-mixB\Inkling-2-Mini-Unbound-mixB.gguf" Q6_K 20
echo [%date% %time%] quantize exit %ERRORLEVEL%
