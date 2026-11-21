import { type CSSProperties, forwardRef, useEffect, useImperativeHandle, useRef } from 'react'

export interface VideoPlayerHandle {
  seekTo(seconds: number): void
}

interface VideoPlayerProps {
  youtubeVideoId: string | null
  streamingUrl: string | null
  localFile: File | null
  onTimeUpdate: (seconds: number) => void
}

export const VideoPlayer = forwardRef<VideoPlayerHandle, VideoPlayerProps>(
  function VideoPlayer({ youtubeVideoId, streamingUrl, localFile, onTimeUpdate }, ref) {
    const videoRef = useRef<HTMLVideoElement>(null)
    const iframeRef = useRef<HTMLIFrameElement>(null)
    const objectUrlRef = useRef<string | null>(null)
    const pollRef = useRef<ReturnType<typeof setInterval> | null>(null)

    // Create / revoke object URL for local files
    useEffect(() => {
      if (!localFile) return
      const url = URL.createObjectURL(localFile)
      objectUrlRef.current = url
      if (videoRef.current) videoRef.current.src = url
      return () => {
        URL.revokeObjectURL(url)
        objectUrlRef.current = null
      }
    }, [localFile])

    // Poll YouTube iframe for current time
    useEffect(() => {
      if (!youtubeVideoId) {
        if (pollRef.current) clearInterval(pollRef.current)
        return
      }
      const handler = (e: MessageEvent) => {
        try {
          const data = typeof e.data === 'string' ? JSON.parse(e.data) : e.data
          if (data?.event === 'infoDelivery' && typeof data?.info?.currentTime === 'number') {
            onTimeUpdate(data.info.currentTime)
          }
        } catch {
          // ignore non-JSON messages
        }
      }
      window.addEventListener('message', handler)
      pollRef.current = setInterval(() => {
        iframeRef.current?.contentWindow?.postMessage(
          JSON.stringify({ event: 'listening' }),
          '*',
        )
      }, 500)
      return () => {
        window.removeEventListener('message', handler)
        if (pollRef.current) clearInterval(pollRef.current)
      }
    }, [youtubeVideoId, onTimeUpdate])

    useImperativeHandle(ref, () => ({
      seekTo(seconds) {
        if (youtubeVideoId && iframeRef.current?.contentWindow) {
          iframeRef.current.contentWindow.postMessage(
            JSON.stringify({ event: 'command', func: 'seekTo', args: [seconds, true] }),
            '*',
          )
        } else if (videoRef.current) {
          videoRef.current.currentTime = seconds
        }
      },
    }))

    const containerStyle: CSSProperties = {
      width: '100%',
      backgroundColor: '#000',
      aspectRatio: '16/9',
    }

    if (youtubeVideoId) {
      return (
        <div style={containerStyle}>
          <iframe
            ref={iframeRef}
            style={{ width: '100%', height: '100%', border: 'none' }}
            src={`https://www.youtube-nocookie.com/embed/${youtubeVideoId}?enablejsapi=1&origin=${encodeURIComponent(window.location.origin)}`}
            allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
            allowFullScreen
            title="Interview video"
          />
        </div>
      )
    }

    if (streamingUrl || localFile) {
      return (
        <div style={containerStyle}>
          <video
            ref={videoRef}
            style={{ width: '100%', height: '100%' }}
            controls
            src={streamingUrl ?? undefined}
            onTimeUpdate={e => onTimeUpdate(e.currentTarget.currentTime)}
          />
        </div>
      )
    }

    return null
  },
)
