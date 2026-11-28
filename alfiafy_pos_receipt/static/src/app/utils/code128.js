/**
 * Code 128 (code set B) barcode as an SVG data URL, generated in the browser so
 * that the POS prints the receipt barcode without calling the server (offline).
 * Port of the generator of AlFiafy_POS_Receipt.html.
 *
 * The server prints the same value with reportlab (PosOrderReceipt._alf_barcode):
 * both images have a 5:1 ratio and are scaled to the same width on the receipt.
 */

// Bar / space widths of the 107 Code 128 symbols (index = symbol value)
const PATTERNS = [
    "212222", "222122", "222221", "121223", "121322", "131222", "122213", "122312", "132212", "221213",
    "221312", "231212", "112232", "122132", "122231", "113222", "123122", "123221", "223211", "221132",
    "221231", "213212", "223112", "312131", "311222", "321122", "321221", "312212", "322112", "322211",
    "212123", "212321", "232121", "111323", "131123", "131321", "112313", "132113", "132311", "211313",
    "231113", "231311", "112133", "112331", "132131", "113123", "113321", "133121", "313121", "211331",
    "231131", "213113", "213311", "213131", "311123", "311321", "331121", "312113", "312311", "332111",
    "314111", "221411", "431111", "111224", "111422", "121124", "121421", "141122", "141221", "112214",
    "112412", "122114", "122411", "142112", "142211", "241211", "221114", "413111", "241112", "134111",
    "111242", "121142", "121241", "114212", "124112", "124211", "411212", "421112", "421211", "212141",
    "214121", "412121", "111143", "111341", "131141", "114113", "114311", "411113", "411311", "113141",
    "114131", "311141", "411131", "211412", "211214", "211232", "2331112",
];
const START_B = 104;
const STOP = 106;
const QUIET_ZONE = 10; // modules of white space on each side
const BAR_HEIGHT = 50;

/**
 * @param {string} text printable ASCII (other characters are skipped)
 * @param {{width?: number, height?: number}} [size] intrinsic size of the image
 * @returns {string} SVG markup
 */
export function code128Svg(text, { width = 600, height = 120 } = {}) {
    const codes = [START_B];
    for (const char of String(text)) {
        const code = char.charCodeAt(0);
        if (code >= 32 && code <= 126) {
            codes.push(code - 32);
        }
    }
    let checksum = START_B;
    for (let i = 1; i < codes.length; i++) {
        checksum += codes[i] * i;
    }
    codes.push(checksum % 103, STOP);

    let x = QUIET_ZONE;
    let bars = "";
    for (const code of codes) {
        const pattern = PATTERNS[code];
        for (let i = 0; i < pattern.length; i++) {
            const moduleWidth = Number(pattern[i]);
            if (i % 2 === 0) {
                bars += `<rect x="${x}" y="0" width="${moduleWidth}" height="${BAR_HEIGHT}"/>`;
            }
            x += moduleWidth;
        }
    }
    const totalWidth = x + QUIET_ZONE;
    return (
        `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" ` +
        `viewBox="0 0 ${totalWidth} ${BAR_HEIGHT}" preserveAspectRatio="none" shape-rendering="crispEdges">` +
        `<rect width="${totalWidth}" height="${BAR_HEIGHT}" fill="#ffffff"/>` +
        `<g fill="#000000">${bars}</g></svg>`
    );
}

/**
 * @param {string} text
 * @returns {string|false} data URL of the barcode, false without text
 */
export function code128DataUrl(text) {
    if (!text) {
        return false;
    }
    return "data:image/svg+xml;base64," + window.btoa(code128Svg(text));
}
