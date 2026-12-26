import axios from "axios";
import { useEffect, useState } from "react";
import PhotoLightbox from "../components/PhotoLightbox";
import { isReadOnlyDeployment } from "../deployment";
import { apiErrorMessage, deletePhoto } from "../photoApi";

interface Photo {
  id: string;
  filename: string;
  uploaded_at: string;
  file_size: number;
  caption?: string;
}

export default function Gallery() {
  const readOnly = isReadOnlyDeployment();
  const [photos, setPhotos] = useState<Photo[]>([]);
  const [failedIds, setFailedIds] = useState<Set<string>>(new Set());
  const [pendingDelete, setPendingDelete] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [nextOffset, setNextOffset] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function loadPage(offset: string | null) {
    setLoading(true);
    setError(null);
    try {
      const { data } = await axios.get<{
        photos: Photo[];
        next_offset: string | null;
      }>("/api/photos", { params: offset ? { offset } : {} });
      setPhotos((prev) => (offset ? [...prev, ...data.photos] : data.photos));
      setNextOffset(data.next_offset);
    } catch {
      setError("Failed to load photos.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadPage(null);
  }, []);

  async function handleDelete(id: string) {
    if (pendingDelete !== id) {
      setPendingDelete(id);
      setTimeout(
        () => setPendingDelete((prev) => (prev === id ? null : prev)),
        3000,
      );
      return;
    }
    setPendingDelete(null);
    setError(null);
    setDeletingId(id);
    try {
      await deletePhoto(id);
      setPhotos((prev) => prev.filter((p) => p.id !== id));
      setExpandedId((prev) => (prev === id ? null : prev));
    } catch (error) {
      setError(apiErrorMessage(error, "Delete failed."));
    } finally {
      setDeletingId(null);
    }
  }

  function handleImageError(id: string) {
    setFailedIds((prev) => new Set([...prev, id]));
  }

  function handleCaptionUpdated(id: string, caption: string) {
    setPhotos((prev) => prev.map((p) => (p.id === id ? { ...p, caption } : p)));
  }

  return (
    <>
      <h1>Gallery</h1>

      {photos.length > 0 && (
        <div className="photo-grid">
          {photos.map((p) => (
            <div key={p.id} className="photo-tile">
              {failedIds.has(p.id) ? (
                <div className="missing-photo">
                  Image unavailable ({p.filename})
                </div>
              ) : (
                <img
                  src={`/api/photos/${p.id}`}
                  alt={p.filename}
                  onError={() => handleImageError(p.id)}
                  onClick={() => setExpandedId(p.id)}
                />
              )}
              {!readOnly && (
                <button
                  className="delete-btn"
                  onClick={() => handleDelete(p.id)}
                  disabled={deletingId === p.id}
                  title="Delete photo"
                  aria-label={
                    pendingDelete === p.id
                      ? `Confirm deletion of ${p.filename}`
                      : `Delete ${p.filename}`
                  }
                >
                  {deletingId === p.id
                    ? "..."
                    : pendingDelete === p.id
                      ? "Confirm?"
                      : "Del"}
                </button>
              )}
            </div>
          ))}
        </div>
      )}

      {photos.length === 0 && !loading && (
        <p className="loading">No photos indexed yet.</p>
      )}

      {nextOffset && (
        <button
          onClick={() => loadPage(nextOffset)}
          disabled={loading}
          style={{ marginTop: 20 }}
        >
          {loading ? "Loading..." : "Load more"}
        </button>
      )}

      {error && !expandedId && <p style={{ color: "red" }}>{error}</p>}

      {expandedId && photos.some((p) => p.id === expandedId) && (
        <PhotoLightbox
          id={expandedId}
          filename={photos.find((p) => p.id === expandedId)!.filename}
          caption={photos.find((p) => p.id === expandedId)!.caption}
          pendingDelete={pendingDelete === expandedId}
          deleting={deletingId === expandedId}
          readOnly={readOnly}
          deleteError={error}
          onDelete={() => handleDelete(expandedId)}
          onClose={() => setExpandedId(null)}
          onCaptionUpdated={(caption) =>
            handleCaptionUpdated(expandedId, caption)
          }
        />
      )}
    </>
  );
}
