package com.hoss.open_imagine_phone

import android.content.Context
import android.net.Uri
import androidx.core.content.FileProvider
import java.io.File
import java.io.IOException

/**
 * The one picture that this app offers to other apps. Android hands another app an address and
 * not the bytes, so the picture stands in the app's cache until the next one replaces it.
 */
object SharedPicture {
    private const val FOLDER = "shared"

    fun put(context: Context, png: ByteArray): Uri {
        val folder = File(context.cacheDir, FOLDER)
        if (!folder.isDirectory && !folder.mkdirs()) throw IOException("No folder for the picture")
        folder.listFiles()?.forEach { it.delete() }
        // A new name each time: an app that saw the last address may show the last picture again.
        val file = File(folder, "open-imagine-${System.currentTimeMillis()}.png")
        file.writeBytes(png)
        return FileProvider.getUriForFile(context, "${context.packageName}.pictures", file)
    }
}
