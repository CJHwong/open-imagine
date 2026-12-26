package com.hoss.open_imagine_phone

import android.app.Activity
import android.content.ClipData
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Point
import android.graphics.Rect
import android.view.DragEvent
import android.view.View
import java.io.File

/** The picture under the finger, on its way to another app. The WebView's own drag carries only words. */
class PictureDrag(private val activity: Activity) {
    private class Offer(val file: File, val face: Bitmap)

    @Volatile
    private var offer: Offer? = null

    /** Off the main thread: it writes the file and decodes a small face for the finger. */
    fun prepare(name: String, bytes: ByteArray) {
        val face = smallFace(bytes) ?: throw IllegalArgumentException("Android cannot read the picture.")
        // Each hold offers its picture, and most holds only open the menu. No app knows those files.
        offer?.file?.parentFile?.deleteRecursively()
        offer = Offer(SharedFile.put(activity, SharedFile.Way.DRAG, name, bytes), face)
    }

    /** `ended` gets true when an app took the picture. It is called once, also when no drag starts. */
    fun start(ended: (Boolean) -> Unit) {
        val carried = offer ?: return ended(false)
        offer = null
        val decor = activity.window.decorView
        decor.setOnDragListener { _, event ->
            if (event.action == DragEvent.ACTION_DRAG_ENDED) {
                decor.setOnDragListener(null)
                ended(event.result)
            }
            event.action == DragEvent.ACTION_DRAG_STARTED
        }
        val clip = ClipData.newUri(activity.contentResolver, "Open Imagine", SharedFile.address(activity, carried.file))
        val open = View.DRAG_FLAG_GLOBAL or View.DRAG_FLAG_GLOBAL_URI_READ
        if (decor.startDragAndDrop(clip, Face(carried.face), null, open)) return
        decor.setOnDragListener(null)
        ended(false)
    }

    private fun smallFace(bytes: ByteArray): Bitmap? {
        val size = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size, size)
        val longest = maxOf(size.outWidth, size.outHeight)
        val side = activity.resources.displayMetrics.density * FACE_DP
        val smaller = BitmapFactory.Options().apply { inSampleSize = maxOf(1, (longest / side).toInt()) }
        return BitmapFactory.decodeByteArray(bytes, 0, bytes.size, smaller)
    }

    private inner class Face(private val face: Bitmap) : View.DragShadowBuilder() {
        private val scale = activity.resources.displayMetrics.density * FACE_DP / maxOf(face.width, face.height)
        private val wide = maxOf(1, (face.width * scale).toInt())
        private val high = maxOf(1, (face.height * scale).toInt())

        override fun onProvideShadowMetrics(size: Point, touch: Point) {
            size.set(wide, high)
            touch.set(wide / 2, high / 2)
        }

        override fun onDrawShadow(canvas: Canvas) = canvas.drawBitmap(face, null, Rect(0, 0, wide, high), null)
    }

    private companion object {
        const val FACE_DP = 160
    }
}
