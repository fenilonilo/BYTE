#include "face.h"

#include <string.h>

#include "board.h"
#include "driver/gpio.h"
#include "driver/ledc.h"
#include "driver/spi_master.h"
#include "esp_heap_caps.h"
#include "esp_lcd_ili9341.h"
#include "esp_lcd_panel_io.h"
#include "esp_lcd_panel_ops.h"
#include "esp_lcd_panel_vendor.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"

#define W 320
#define H 240
#define STRIP 20
#define CELL 18
#define GRID_X ((W - 16 * CELL) / 2)
#define GRID_Y 22
#define BACKLIGHT_PERCENT 80

/* sdkconfig.h only defines the options that are on */
#ifndef CONFIG_BYTE_LCD_MIRROR_X
#define CONFIG_BYTE_LCD_MIRROR_X 0
#endif
#ifndef CONFIG_BYTE_LCD_MIRROR_Y
#define CONFIG_BYTE_LCD_MIRROR_Y 0
#endif
#ifndef CONFIG_BYTE_LCD_INVERT
#define CONFIG_BYTE_LCD_INVERT 0
#endif

static const char *TAG = "face";
/* RGB565, byte-swapped because the SPI sends the high byte first */
#define C(rgb) ((uint16_t)__builtin_bswap16((uint16_t)(rgb)))
static const uint16_t BG = C(0x0000), WHITE = C(0xF79E), RED = C(0xE8E3), GREEN = C(0x2E8A),
                      GREY = C(0x4A69), AMBER = C(0xFD20);

/* 16x10 pixel-art faces, the same ones shown in the wiring guide. '#' white, 'r' red. */
typedef const char *face_rows_t[10];
static face_rows_t IDLE = {"................", "................", "..###......###..", "..###......###..",
                           "..###......###..", "................", "................", ".....######.....",
                           "................", "................"};
static face_rows_t BLINK = {"................", "................", "................", "................",
                            "..###......###..", "................", "................", ".....######.....",
                            "................", "................"};
static face_rows_t LISTEN = {"..####....####..", "..####....####..", "..####....####..", "..####....####..",
                             "................", "................", "......####......", "......#..#......",
                             "......####......", "................"};
static face_rows_t THINK = {"................", "....##......##..", "....##......##..", "................",
                            "................", "................", "................", "....#..#..#.....",
                            "................", "................"};
static face_rows_t SPEAK[3] = {
    {"................", "..###......###..", "..###......###..", "..###......###..", "................",
     "................", ".....######.....", "................", "................", "................"},
    {"................", "..###......###..", "..###......###..", "..###......###..", "................",
     ".....######.....", ".....#....#.....", ".....######.....", "................", "................"},
    {"................", "..###......###..", "..###......###..", "..###......###..", "................",
     "....########....", "....#......#....", "....#......#....", ".....######.....", "................"},
};
static face_rows_t MUTED = {"................", "..###......###..", "..###......###..", "..###......###..",
                            "................", "................", ".....r....r.....", "......r..r......",
                            ".......rr.......", "......r..r......"};
static face_rows_t OFFLINE = {"................", "..#.#......#.#..", "...#........#...", "..#.#......#.#..",
                              "................", "................", "................", ".....######.....",
                              "................", "................"};
static face_rows_t ALARM = {".......rr.......", "..###..rr..###..", "..###..rr..###..", "..###..rr..###..",
                            ".......rr.......", "................", ".......rr.......", "................",
                            "....########....", "....#......#...."};
static face_rows_t SETUP = {"......rrrr......", ".....r....r.....", "..........r.....", ".........r......",
                            "........r.......", "........r.......", "................", "........r.......",
                            "................", "................"};

static face_rows_t LIVELY = {"................", "..###......###..", "..###......###..", "..###......###..",
                             "................", "................", "...#........#...", "....########....",
                             "................", "................"};
static face_rows_t SLEEPY = {"............###.", ".............#..", "............###.", "................",
                             "..###......###..", "................", "................", "......####......",
                             "................", "................"};
static face_rows_t WORRIED = {"....#......#....", "...#........#...", "..###......###..", "..###......###..",
                              "................", "................", "................", "......####......",
                              ".....#....#.....", "................"};
static face_rows_t PROUD = {"................", "...#........#...", "..#.#......#.#..", ".#...#....#...#.",
                            "................", "................", "....########....", ".....######.....",
                            "................", "................"};
static face_rows_t FOCUS = {"................", "................", ".#####....#####.", "...##......##...",
                            "................", "................", "................", "......####......",
                            "................", "................"};

/* 3x5 digits for the minutes left of a focus, one bit per pixel */
static const uint16_t DIGITS[10] = {0x7B6F, 0x2C97, 0x73E7, 0x72CF, 0x5BC9,
                                    0x79CF, 0x79EF, 0x7249, 0x7BEF, 0x7BCF};
#define DIGIT_CELL 6
#define DIGITS_Y 206

static face_hooks_t s_hooks;
static esp_lcd_panel_handle_t s_panel;
static SemaphoreHandle_t s_done;
static uint16_t *s_strip;

static bool on_flushed(esp_lcd_panel_io_handle_t io, esp_lcd_panel_io_event_data_t *e, void *ctx)
{
    BaseType_t woke = pdFALSE;
    xSemaphoreGiveFromISR(s_done, &woke);
    return woke == pdTRUE;
}

static void fill(int x0, int y0, int w, int h, int strip_y, uint16_t c)
{
    for (int y = y0 < strip_y ? strip_y : y0; y < y0 + h && y < strip_y + STRIP; y++)
        for (int x = x0; x < x0 + w; x++) s_strip[(y - strip_y) * W + x] = c;
}

static void draw_number(int number, int sy)
{
    int len = number > 99 ? 3 : number > 9 ? 2 : 1;
    int x = (W - len * 4 * DIGIT_CELL + DIGIT_CELL) / 2 + (len - 1) * 4 * DIGIT_CELL;
    for (; len--; number /= 10, x -= 4 * DIGIT_CELL)
        for (int bit = 0; bit < 15; bit++)
            if (DIGITS[number % 10] >> (14 - bit) & 1)
                fill(x + bit % 3 * DIGIT_CELL, DIGITS_Y + bit / 3 * DIGIT_CELL, DIGIT_CELL, DIGIT_CELL,
                     sy, WHITE);
}

static void draw(const char *const *rows, view_t v, bool wifi, bool linked)
{
    for (int sy = 0; sy < H; sy += STRIP) {
        for (int i = 0; i < W * STRIP; i++) s_strip[i] = BG;
        for (int r = 0; r < 10; r++) {
            int y = GRID_Y + r * CELL;
            if (y + CELL <= sy || y >= sy + STRIP) continue;
            for (int c = 0; c < 16; c++) {
                char ch = rows[r][c];
                if (ch != '.') fill(GRID_X + c * CELL, y, CELL - 2, CELL - 2, sy, ch == 'r' ? RED : WHITE);
            }
        }
        if (v.minutes) draw_number(v.minutes, sy);
        if (v.mark) fill(W - 22, 6, 14, 14, sy, AMBER);
        fill(8, 222, 10, 10, sy, wifi ? GREEN : RED);
        fill(24, 222, 10, 10, sy, linked ? GREEN : GREY);
        esp_lcd_panel_draw_bitmap(s_panel, 0, sy, W, sy + STRIP, s_strip);
        xSemaphoreTake(s_done, portMAX_DELAY); /* the strip buffer is reused next pass */
    }
}

static const char *const *pick(face_t f, int mouth, bool blink)
{
    switch (f) {
    case FACE_LISTEN: return LISTEN;
    case FACE_THINK: return THINK;
    case FACE_SPEAK: return SPEAK[mouth > 45 ? 2 : mouth > 12 ? 1 : 0];
    case FACE_MUTED: return MUTED;
    case FACE_OFFLINE: return OFFLINE;
    case FACE_ALARM: return ALARM;
    case FACE_SETUP: return SETUP;
    case FACE_LIVELY: return LIVELY;
    case FACE_SLEEPY: return SLEEPY;
    case FACE_WORRIED: return WORRIED;
    case FACE_PROUD: return PROUD;
    case FACE_FOCUS: return FOCUS;
    default: return blink ? BLINK : IDLE;
    }
}

/* A press that lasts two polls in a row (40 ms) counts once, on the way down. */
typedef struct {
    int pin, held;
    bool down;
} button_t;

static bool pressed(button_t *b)
{
    bool low = gpio_get_level(b->pin) == 0;
    b->held = low ? b->held + 1 : 0;
    if (!low) b->down = false;
    if (b->held >= 2 && !b->down) {
        b->down = true;
        return true;
    }
    return false;
}

static void ui_task(void *arg)
{
    button_t touch = {.pin = PIN_TOUCH_IRQ}, boot = {.pin = PIN_BOOT_BTN}, mute = {.pin = PIN_MUTE_BTN};
    const char *const *last = NULL;
    int last_dots = -1;
    view_t shown = {0};
    for (;;) {
        if (pressed(&touch) | pressed(&boot)) s_hooks.on_tap();
        if (pressed(&mute)) s_hooks.on_mute();

        int64_t ms = esp_timer_get_time() / 1000;
        bool blink = ms % 4000 < 150;
        view_t v = s_hooks.view();
        const char *const *rows = pick(v.face, s_hooks.mouth(), blink);
        int dots = s_hooks.wifi() | s_hooks.linked() << 1;
        if (rows != last || dots != last_dots || v.minutes != shown.minutes || v.mark != shown.mark) {
            draw(rows, v, dots & 1, dots & 2);
            shown = v;
            last = rows;
            last_dots = dots;
        }
        vTaskDelay(pdMS_TO_TICKS(20));
    }
}

static void init_panel(void)
{
    spi_bus_config_t bus = {.sclk_io_num = PIN_SPI_SCK, .mosi_io_num = PIN_SPI_MOSI,
                            .miso_io_num = PIN_SPI_MISO, .quadwp_io_num = -1, .quadhd_io_num = -1,
                            .max_transfer_sz = W * STRIP * 2 + 8};
    ESP_ERROR_CHECK(spi_bus_initialize(SPI2_HOST, &bus, SPI_DMA_CH_AUTO));

    esp_lcd_panel_io_handle_t io;
    esp_lcd_panel_io_spi_config_t io_cfg = {.cs_gpio_num = PIN_LCD_CS, .dc_gpio_num = PIN_LCD_DC,
                                            .spi_mode = 0, .pclk_hz = 40 * 1000 * 1000,
                                            .trans_queue_depth = 4, .on_color_trans_done = on_flushed,
                                            .lcd_cmd_bits = 8, .lcd_param_bits = 8};
    ESP_ERROR_CHECK(esp_lcd_new_panel_io_spi((esp_lcd_spi_bus_handle_t)SPI2_HOST, &io_cfg, &io));

    esp_lcd_panel_dev_config_t dev = {.reset_gpio_num = PIN_LCD_RST,
                                      .rgb_ele_order = LCD_RGB_ELEMENT_ORDER_BGR, .bits_per_pixel = 16};
#if CONFIG_BYTE_LCD_ST7789
    ESP_ERROR_CHECK(esp_lcd_new_panel_st7789(io, &dev, &s_panel));
#else
    ESP_ERROR_CHECK(esp_lcd_new_panel_ili9341(io, &dev, &s_panel));
#endif
    ESP_ERROR_CHECK(esp_lcd_panel_reset(s_panel));
    ESP_ERROR_CHECK(esp_lcd_panel_init(s_panel));
    esp_lcd_panel_swap_xy(s_panel, true); /* landscape */
    esp_lcd_panel_mirror(s_panel, CONFIG_BYTE_LCD_MIRROR_X, CONFIG_BYTE_LCD_MIRROR_Y);
    esp_lcd_panel_invert_color(s_panel, CONFIG_BYTE_LCD_INVERT);
    esp_lcd_panel_disp_on_off(s_panel, true);
}

static void init_touch(void)
{
    /* Only "is it touched" is needed: the XPT2046 pulls T_IRQ low while pressed. One command
     * puts it in power-down with that interrupt enabled; it then never answers again. */
    spi_device_handle_t dev;
    spi_device_interface_config_t cfg = {.clock_speed_hz = 1000 * 1000, .mode = 0,
                                         .spics_io_num = PIN_TOUCH_CS, .queue_size = 1};
    ESP_ERROR_CHECK(spi_bus_add_device(SPI2_HOST, &cfg, &dev));
    spi_transaction_t t = {.length = 24, .flags = SPI_TRANS_USE_TXDATA, .tx_data = {0x80, 0, 0}};
    spi_device_polling_transmit(dev, &t);
}

static void init_inputs_and_light(void)
{
    gpio_config_t in = {.pin_bit_mask = 1ULL << PIN_TOUCH_IRQ | 1ULL << PIN_MUTE_BTN | 1ULL << PIN_BOOT_BTN,
                        .mode = GPIO_MODE_INPUT, .pull_up_en = GPIO_PULLUP_ENABLE};
    gpio_config(&in);
    ledc_timer_config_t tm = {.speed_mode = LEDC_LOW_SPEED_MODE, .duty_resolution = LEDC_TIMER_10_BIT,
                              .timer_num = LEDC_TIMER_0, .freq_hz = 5000, .clk_cfg = LEDC_AUTO_CLK};
    ledc_timer_config(&tm);
    ledc_channel_config_t ch = {.gpio_num = PIN_LCD_LED, .speed_mode = LEDC_LOW_SPEED_MODE,
                                .channel = LEDC_CHANNEL_0, .timer_sel = LEDC_TIMER_0,
                                .duty = 1023 * BACKLIGHT_PERCENT / 100};
    ledc_channel_config(&ch);
}

void face_init(const face_hooks_t *hooks)
{
    s_hooks = *hooks;
    s_done = xSemaphoreCreateBinary();
    s_strip = heap_caps_malloc(W * STRIP * 2, MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL);
    ESP_ERROR_CHECK(s_strip ? ESP_OK : ESP_ERR_NO_MEM);
    init_panel();
    init_touch();
    init_inputs_and_light();
    xTaskCreatePinnedToCore(ui_task, "ui", 4096, NULL, 4, NULL, 0);
    ESP_LOGI(TAG, "display up");
}
