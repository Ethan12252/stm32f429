# AGENTS.md — STM32F429 Discovery & Polling vs. DMA 實驗專案

本檔案供接手此專案的開發者與 AI Agent 快速理解環境、硬體限制、工作流程與風格慣例。

## 1. 專案目標與目錄結構

本 repo 包含 STM32F429 Discovery 裸機 / CMSIS 韌體專案，以及課程口頭報告《Polling vs. DMA 實測觀察：以 STM32F429 驅動 ILI9341 LCD 為例》的完整技術底稿、投影片與圖表。

```text
stm32f429/
├── AGENTS.md                 # 本文件
├── README.md                 # 本機工具鏈路徑與基本索引
├── cmsis/Include/            # ST 官方 CMSIS Device F4 + ARM CMSIS Core 標頭檔
├── stm32f429_blink/          # 最小裸機範本（SysTick + PG13/PG14 閃爍）
├── stm32f429_lcd_dma/        # 主力實驗韌體（SPI5 + ILI9341 + Polling vs. DMA2）
└── docs/
    ├── DS_stm32f427vg.pdf    # STM32F427/429 Datasheet
    ├── ILI9341.pdf           # ILI9341 LCD 驅動 IC Datasheet
    ├── um1670-*.pdf          # STM32F429I-DISCO User Manual
    ├── presentation_plan.md  # 報告大綱與進度
    ├── presentation_notes.md # 完整技術底稿（含頻寬推導、踩坑與 Q&A）
    ├── slides.md             # Marp 投影片原始碼（default theme，16:9）
    ├── slides.pdf            # 由 Marp 匯出的投影片 PDF
    ├── *.drawio              # draw.io 流程圖 / 架構圖 / 時間軸原始檔
    └── *.png                 # 投影片嵌入圖（draw.io 2x 匯出 + 官方 PDF 截圖）
```

## 2. 硬體規格與關鍵踩坑（實作必讀）

- **開發板型號**：`STM32F429I-DISCO`（ST-LINK/V2，USB VID `0483` / PID `3748`），**沒有內建 ST-LINK VCP**，勿假設 `USART1` 可免外接線印字。
- **時脈與 SPI 速度**：使用預設 16 MHz HSI，`SPI5`（APB2）分頻 `/4` = **4 MHz**。滿屏 240×320 RGB565 為 153,600 bytes（1,228,800 bits），單幀約 **310 ms**。
- **核心實驗結論**：Polling 與 DMA 的單幀刷屏時間相近（瓶頸在 4 MHz SPI 時脈），真正差異在 **CPU 佔用率（~100% vs. < 1%）** 與主迴圈並行能力。
- **SPI5 共線衝突**：板載陀螺儀 L3GD20 與 LCD 共用 `SPI5`，初始化時必須把 `PC1`（`NCS_MEMS_SPI`）拉 High。
- **DMA2 單次長度上限**：`DMA2_Stream4->NDTR` 為 16-bit（最大 65,535），無法一次送完 153,600 bytes。實作採用 32 列 `strip_buf`（15,360 bytes）分 10 段，在 `DMA2_Stream4_IRQHandler`（`TCIF4`）中斷內自動串接。
- **記憶體限制**：64 KB CCM RAM（`0x10000000`）未連接 DMA2，DMA buffer 必須放在主 SRAM（`0x20000000`）。
- **LED 心跳燈位置**：`PG13`（50 ms 切換）必須放在 `main()` 主迴圈而非 `SysTick_Handler`，否則 Polling 期間中斷仍會搶佔 CPU，會掩蓋阻塞現象。
- **腳位速查**：
  - `PF7` / `PF9`：`SPI5_SCK` / `SPI5_MOSI`（AF5）
  - `PC2`：`CSX`（Low 有效）；`PD13`：`DCX`（Low=指令，High=資料）；`PD12`：`RDX`（維持 High）；`PC1`：Gyro CS（維持 High）
  - `PA0`：User Button `B1`（切換 Polling / DMA）
  - `PG13`：綠燈 `LD3`（50 ms 心跳）；`PG14`：紅燈 `LD4`（滅 = Polling，亮 = DMA）

## 3. 環境依賴與跨機接手說明

### 工具鏈與來源
- **原開發環境（Windows）**：透過 Scoop 安裝的 **MSYS2 UCRT64**（`arm-none-eabi-gcc`、`cmake`、`ninja`）搭配 **STM32CubeProgrammer**（`STM32_Programmer_CLI`）。
- **換機器建置（Windows / Linux / macOS）**：
  - `stm32f429_*/arm-none-eabi-gcc.cmake` 內的 `TOOLCHAIN_BIN` 目前寫死為原作者本機的 MSYS2 路徑（`C:/Users/user/scoop/apps/msys2/current/ucrt64/bin`）。
  - 在其他環境接手時，請將 `TOOLCHAIN_BIN` 改成該機器的 `arm-none-eabi-gcc` 所在目錄（若已在 `PATH` 內可直接改寫為不帶前綴的命令名）。
  - 燒錄工具除了 `STM32_Programmer_CLI`，也可改用 `st-flash write build/lcd_dma.bin 0x08000000` 或 `openocd`。
- **CMSIS 標頭檔來源**：`cmsis/Include/` 已直接提交在 repo 內（clone 後免額外下載），來源如下：
  - Device headers（`stm32f429xx.h`、`stm32f4xx.h`、`system_stm32f4xx.h`）：`https://github.com/STMicroelectronics/cmsis-device-f4`（`Include/`）
  - Core headers（`core_cm4.h`、`cmsis_compiler.h`、`cmsis_gcc.h`、`cmsis_version.h`、`mpu_armv7.h`）：`https://github.com/STMicroelectronics/STM32CubeF4`（`Drivers/CMSIS/Include/`）
- **文件與圖表工具（僅修改簡報 / 圖表時需要）**：`marp`（`@marp-team/marp-cli`）與 `draw.io` Desktop CLI。

## 4. 常用指令

### 編譯與燒錄（PowerShell）

```powershell
# 建置 stm32f429_lcd_dma（先確認 arm-none-eabi-gcc.cmake 的 TOOLCHAIN_BIN）
Set-Location .\stm32f429_lcd_dma
cmake -B build -G Ninja -DCMAKE_TOOLCHAIN_FILE=arm-none-eabi-gcc.cmake
cmake --build build

# 燒錄至 STM32F429
STM32_Programmer_CLI.exe -c port=SWD mode=UR -w .\build\lcd_dma.bin 0x08000000 -v -rst
```

### 投影片轉 PDF（Marp CLI）
```powershell
marp --no-stdin --allow-local-files .\docs\slides.md --pdf -o .\docs\slides.pdf
```
- 務必帶 `--no-stdin`（避免在非互動 shell 中卡住等 stdin）與 `--allow-local-files`（讀取同目錄圖片）。

### draw.io 匯出 PNG（draw.io Desktop CLI）
```powershell
# 建議在 docs/ 目錄下以相對路徑執行（draw.io CLI 對部分絕對路徑會報錯）
Set-Location .\docs
draw.io.exe -x -f png -e -b 10 -s 2 -o <name>.png <name>.drawio
```

## 5. 風格與維護慣例

- **程式碼**：維持 Bare-metal C + 官方 CMSIS（`#include "stm32f4xx.h"`），不使用 HAL 或手打 hex 暫存器位址；`build/` 產物不進 Git。
- **投影片（`docs/slides.md`）**：使用 Marp `default` theme，每頁維持精簡要點，把敘述留給口頭講解；避免濫用粗體、破折號與宣傳語氣。
- **圖表**：使用 `draw.io`（保留 `.drawio` 原始檔並匯出 2x `.png`）或直接裁切 `docs/` 官方 PDF 圖表，**不要手寫 SVG**；配色保持低飽和或純灰階。
