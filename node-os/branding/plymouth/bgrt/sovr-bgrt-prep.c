/* sovr-bgrt-prep.c — Extrae /sys/firmware/acpi/bgrt/image (BMP) a PNG y actualiza sovr-node.script */
#include <png.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int read_int_file(const char *path, int *out) {
  FILE *f = fopen(path, "r");
  if (!f) return -1;
  int rc = fscanf(f, "%d", out);
  fclose(f);
  return (rc == 1) ? 0 : -1;
}

static uint16_t u16le(const uint8_t *p) { return (uint16_t)p[0] | ((uint16_t)p[1] << 8); }
static uint32_t u32le(const uint8_t *p) {
  return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static int32_t s32le(const uint8_t *p) { return (int32_t)u32le(p); }

static int write_png_from_bmp(const char *bmp_path, const char *png_path) {
  FILE *fp = fopen(bmp_path, "rb");
  if (!fp) return -1;
  fseek(fp, 0, SEEK_END);
  long fsize = ftell(fp);
  fseek(fp, 0, SEEK_SET);
  if (fsize < 54 || fsize > 32 * 1024 * 1024) { fclose(fp); return -1; }

  uint8_t *buf = malloc((size_t)fsize);
  if (!buf) { fclose(fp); return -1; }
  if (fread(buf, 1, (size_t)fsize, fp) != (size_t)fsize) { free(buf); fclose(fp); return -1; }
  fclose(fp);

  if (buf[0] != 'B' || buf[1] != 'M') { free(buf); return -1; }
  uint32_t px_off = u32le(buf + 10);
  uint32_t dib_sz = u32le(buf + 14);
  if (dib_sz < 40 || (long)px_off >= fsize) { free(buf); return -1; }

  int32_t w = s32le(buf + 18);
  int32_t h_raw = s32le(buf + 22);
  int top_down = (h_raw < 0);
  int32_t h = top_down ? -h_raw : h_raw;
  uint16_t bpp = u16le(buf + 28);
  uint32_t comp = u32le(buf + 30);
  if (w <= 0 || h <= 0 || w > 8192 || h > 8192 || (bpp != 24 && bpp != 32) || (comp != 0 && comp != 3)) {
    free(buf);
    return -1;
  }

  size_t src_stride = (((size_t)w * (size_t)bpp + 31) / 32) * 4;
  if ((size_t)px_off + src_stride * (size_t)h > (size_t)fsize) { free(buf); return -1; }

  FILE *out = fopen(png_path, "wb");
  if (!out) { free(buf); return -1; }

  png_structp png = png_create_write_struct(PNG_LIBPNG_VER_STRING, NULL, NULL, NULL);
  png_infop info = png ? png_create_info_struct(png) : NULL;
  if (!png || !info || setjmp(png_jmpbuf(png))) {
    if (png) png_destroy_write_struct(&png, info ? &info : NULL);
    fclose(out);
    free(buf);
    return -1;
  }

  png_init_io(png, out);
  png_set_compression_level(png, 1);
  int channels = (bpp == 32) ? 4 : 3;
  png_set_IHDR(png, info, (png_uint_32)w, (png_uint_32)h, 8,
               (bpp == 32) ? PNG_COLOR_TYPE_RGBA : PNG_COLOR_TYPE_RGB,
               PNG_INTERLACE_NONE, PNG_COMPRESSION_TYPE_DEFAULT, PNG_FILTER_TYPE_DEFAULT);
  png_write_info(png, info);

  uint8_t *row = malloc((size_t)w * (size_t)channels);
  if (!row) { png_destroy_write_struct(&png, &info); fclose(out); free(buf); return -1; }

  for (int32_t y = 0; y < h; y++) {
    int32_t src_y = top_down ? y : (h - 1 - y);
    const uint8_t *s = buf + px_off + (size_t)src_y * src_stride;
    for (int32_t x = 0; x < w; x++) {
      row[x * channels + 0] = s[x * channels + 2];
      row[x * channels + 1] = s[x * channels + 1];
      row[x * channels + 2] = s[x * channels + 0];
      if (channels == 4) row[x * 4 + 3] = s[x * 4 + 3];
    }
    png_write_row(png, row);
  }

  free(row);
  png_write_end(png, NULL);
  png_destroy_write_struct(&png, &info);
  fclose(out);
  free(buf);
  return 0;
}

static int patch_script(const char *script_path, int bx, int by) {
  FILE *f = fopen(script_path, "rb");
  if (!f) return -1;
  fseek(f, 0, SEEK_END);
  long len = ftell(f);
  fseek(f, 0, SEEK_SET);
  if (len <= 0 || len > 512 * 1024) { fclose(f); return -1; }
  char *buf = malloc((size_t)len + 1);
  if (!buf) { fclose(f); return -1; }
  if (fread(buf, 1, (size_t)len, f) != (size_t)len) { free(buf); fclose(f); return -1; }
  buf[len] = '\0';
  fclose(f);

  const char *marker = "// SOVR_BGRT_END";
  const char *rest = strstr(buf, marker);
  if (!rest) { free(buf); return -1; }

  FILE *out = fopen(script_path, "wb");
  if (!out) { free(buf); return -1; }
  fprintf(out, "BGRT_PRESENT = 1;\nBGRT_X = %d;\nBGRT_Y = %d;\n%s", bx, by, rest);
  fclose(out);
  free(buf);
  return 0;
}

int main(int argc, char **argv) {
  const char *bgrt_dir = (argc > 1) ? argv[1] : "/sys/firmware/acpi/bgrt";
  const char *out_png = (argc > 2) ? argv[2] : "/usr/share/plymouth/themes/sovr-node/bgrt.png";
  const char *script = (argc > 3) ? argv[3] : "/usr/share/plymouth/themes/sovr-node/sovr-node.script";

  char p_status[512], p_x[512], p_y[512], p_img[512];
  snprintf(p_status, sizeof(p_status), "%s/status", bgrt_dir);
  snprintf(p_x, sizeof(p_x), "%s/xoffset", bgrt_dir);
  snprintf(p_y, sizeof(p_y), "%s/yoffset", bgrt_dir);
  snprintf(p_img, sizeof(p_img), "%s/image", bgrt_dir);

  int status = 0, bx = 0, by = 0;
  if (read_int_file(p_status, &status) != 0 || status != 1) return 0;
  if (read_int_file(p_x, &bx) != 0 || read_int_file(p_y, &by) != 0) return 0;
  if (write_png_from_bmp(p_img, out_png) != 0) return 0;
  patch_script(script, bx, by);
  return 0;
}
