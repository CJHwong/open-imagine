package com.hoss.open_imagine_phone

import android.content.Context
import android.net.Uri
import androidx.core.content.FileProvider
import java.io.File
import java.io.IOException

/**
 * A file that this app offers to other apps. Android hands another app an address and not the
 * bytes, so the file stands in the app's cache for as long as the other app may still read it.
 */
object SharedFile {
    /** Each way out has its own folder, so a share never takes a picture off the clipboard. */
    enum class Way { CLIPBOARD, DRAG, SHARE }

    private const val KEEP_MILLISECONDS = 60L * 60 * 1000

    fun put(context: Context, way: Way, name: String, bytes: ByteArray): File {
        val now = System.currentTimeMillis()
        val folder = File(File(context.cacheDir, "shared"), way.name.lowercase())
        folder.listFiles()?.filter { (it.name.toLongOrNull() ?: 0) < now - KEEP_MILLISECONDS }?.forEach { it.deleteRecursively() }
        // A new address each time: an app that saw the last one may show the last file again.
        val place = File(folder, now.toString())
        if (!place.isDirectory && !place.mkdirs()) throw IOException("No folder for the file")
        val file = File(place, leafName(name))
        file.writeBytes(bytes)
        return file
    }

    fun address(context: Context, file: File): Uri = FileProvider.getUriForFile(context, "${context.packageName}.files", file)

    /**
     * Only a leaf: a name carrying separators or `..` used to point the old path at another file
     * this app can write.
     */
    fun leafName(name: String): String {
        val leaf = name.substringAfterLast('/').substringAfterLast('\\').trim()
        if (leaf.isEmpty() || leaf == "." || leaf == ".." || leaf.any { it.code < 0x20 }) {
            return "download"
        }
        return leaf
    }
}
