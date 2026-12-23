#pragma once
/* Pin map: same as the wiring guide and its 3D model. */

#define PIN_MIC_SCK 4
#define PIN_MIC_WS 5
#define PIN_MIC_SD 6
#define PIN_MUTE_BTN 7

#define PIN_AMP_BCLK 15
#define PIN_AMP_LRC 16
#define PIN_AMP_DIN 17

#define PIN_LCD_RST 8
#define PIN_LCD_DC 9
#define PIN_LCD_CS 10
#define PIN_SPI_MOSI 11
#define PIN_SPI_SCK 12
#define PIN_SPI_MISO 13 /* touch T_DO only: the display's SDO stays unwired */
#define PIN_TOUCH_CS 14
#define PIN_LCD_LED 18
#define PIN_TOUCH_IRQ 21

#define PIN_BOOT_BTN 0 /* the DevKit's BOOT button also works as "tap" */

#define MIC_RATE 16000
#define SPK_RATE 24000
#define MIC_FRAME 640 /* 40 ms at 16 kHz */
