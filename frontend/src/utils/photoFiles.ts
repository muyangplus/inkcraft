export const PHOTO_ACCEPT = 'image/jpeg,image/png,image/webp,image/bmp';

export function isPhotoFile(file: File): boolean {
  return file.type.startsWith('image/') || /\.(jpe?g|png|webp|bmp|heic|heif)$/i.test(file.name);
}

/** The picture turned clockwise by 90 degrees. An orientation tag in the file is applied first. */
export async function rotateQuarterTurn(blob: Blob): Promise<Blob> {
  const image = await createImageBitmap(blob, { imageOrientation: 'from-image' });
  try {
    const canvas = document.createElement('canvas');
    canvas.width = image.height;
    canvas.height = image.width;
    const ctx = canvas.getContext('2d');
    if (!ctx) throw new Error('浏览器无法处理这张照片');
    ctx.translate(canvas.width, 0);
    ctx.rotate(Math.PI / 2);
    ctx.drawImage(image, 0, 0);
    return await new Promise((resolve, reject) =>
      canvas.toBlob(
        (out) => (out ? resolve(out) : reject(new Error('照片过大，浏览器无法旋转'))),
        'image/jpeg',
        0.95,
      ),
    );
  } finally {
    image.close();
  }
}
