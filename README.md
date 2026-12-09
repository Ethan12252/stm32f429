# STM32F429 環境與資源索引

## 硬體目標
- 開發板：STM32F429 Discovery（板載 ST-LINK/V2，USB VID `0483` / PID `3748`）
- MCU：`STM32F42xxx/F43xxx`（Cortex-M4，Device ID `0x419`，Flash 2 MB @ `0x08000000`）
- 板載 User LED：LD3（綠，`PG13`）、LD4（紅，`PG14`）

## 已安裝工具與路徑

### 編譯與建置（MSYS2 UCRT64，未加入系統 PATH）
- 目錄：`C:\Users\user\scoop\apps\msys2\current\ucrt64\bin`
- `arm-none-eabi-gcc.exe`（GCC 16.2.0，含 binutils 2.47 / newlib 4.6.0）
- `arm-none-eabi-objcopy.exe` / `arm-none-eabi-size.exe`
- `cmake.exe`（4.5.1）
- `ninja.exe`（1.13.2）

### 燒錄工具
- `C:\Program Files\STMicroelectronics\STM32Cube\STM32CubeProgrammer\bin\STM32_Programmer_CLI.exe`（v2.24.0）

## 函式庫與標頭檔（`cmsis/`）
- 目錄：`cmsis/Include/`（ST 官方 CMSIS Device F4 + ARM CMSIS Core 標頭檔，風格與 Keil MDK 一致）
  - Device：`stm32f429xx.h`、`stm32f4xx.h`、`system_stm32f4xx.h`
  - Core：`core_cm4.h`、`cmsis_compiler.h`、`cmsis_gcc.h`、`cmsis_version.h`、`mpu_armv7.h`
- 在 CMake 專案中啟用方式：
  ```cmake
  target_include_directories(<target> PRIVATE ${CMAKE_CURRENT_SOURCE_DIR}/../cmsis/Include)
  target_compile_definitions(<target> PRIVATE STM32F429xx)
  ```
- 程式碼直接 `#include "stm32f4xx.h"` 即可使用 `RCC->AHB1ENR`、`SPI5->CR1`、`DMA2_Stream4->CR`、`SysTick_Config()`、`NVIC_EnableIRQ()` 等標準 CMSIS 定義。

## 文件（`docs/`）
- `docs/DS_stm32f427vg.pdf`：STM32F427xx/F429xx Datasheet（Pinout、Memory map、電氣規格）
- `docs/um1670-discovery-kit-with-stm32f429zi-mcu-stmicroelectronics.pdf`：STM32F429I-DISCO / DISC1 User Manual（板載週邊腳位、ST-LINK、線路圖）
- `docs/ILI9341.pdf`：ILI9341 TFT-LCD 驅動 IC Datasheet（指令集、時序、GRAM 規格）
- `docs/presentation_plan.md`：嵌入式系統設計口頭報告規劃
- `docs/presentation_notes.md`：嵌入式系統設計口頭報告完整技術底稿

## 專案列表
- `stm32f429_blink/`：純裸機範本（SysTick + `PG13`/`PG14` 交替閃爍）
  - `arm-none-eabi-gcc.cmake`：CMake toolchain 設定（指向 MSYS2 `ucrt64\bin`）
  - `CMakeLists.txt`：Cortex-M4 編譯參數與 `.bin` 產出
  - `stm32f429zi.ld`：Linker script
  - `startup.c`：向量表與 `Reset_Handler`
  - `main.c`：SysTick + `PG13`/`PG14` 交替閃爍範例
- `stm32f429_lcd_dma/`：CMSIS 版 ILI9341 LCD（SPI5）Polling vs. DMA2 效能與 CPU 並行展示
  - `PA0` 切換 Polling / DMA 模式，`PG13` 綠燈為 50 ms 心跳燈，`PG14` 紅燈為模式指示（滅=Polling、亮=DMA）
  - 實機 Demo 影片：[Google Drive](https://drive.google.com/file/d/1Pj_Q4n7dA3SQA1n7xFd0uYDPwDJIWbne/view?usp=drive_link)

### 常用指令（PowerShell）

建置：
```powershell
$ucrtBin = "$env:USERPROFILE\scoop\apps\msys2\current\ucrt64\bin"
$env:PATH = "$ucrtBin;$env:PATH"
cmake -B build -G Ninja "-DCMAKE_TOOLCHAIN_FILE=arm-none-eabi-gcc.cmake" "-DCMAKE_MAKE_PROGRAM=$ucrtBin/ninja.exe"
cmake --build build
```

燒錄與驗證：
```powershell
& 'C:\Program Files\STMicroelectronics\STM32Cube\STM32CubeProgrammer\bin\STM32_Programmer_CLI.exe' -c port=SWD mode=UR -w .\build\blink.bin 0x08000000 -v -rst
```
