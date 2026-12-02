"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { ChevronRight, House, Plus } from "lucide-react";
import { api } from "@/lib/api";
import {
  mapDocument,
  mapDocuments,
  type BackendKnowledgeDocument,
} from "@/lib/mappers";
import { DeleteDocumentDialog } from "@/components/admin/knowledge-base/DeleteDocumentDialog";
import { DocumentCategories } from "@/components/admin/knowledge-base/DocumentCategories";
import { DocumentFilters } from "@/components/admin/knowledge-base/DocumentFilters";
import { DocumentFormDialog } from "@/components/admin/knowledge-base/DocumentFormDialog";
import { DocumentPreview } from "@/components/admin/knowledge-base/DocumentPreview";
import { DocumentTable } from "@/components/admin/knowledge-base/DocumentTable";
import { DocumentUpload } from "@/components/admin/knowledge-base/DocumentUpload";
import { KnowledgeBaseOverview } from "@/components/admin/knowledge-base/KnowledgeBaseOverview";
import { EmergencyContactsSettings } from "@/components/admin/settings/EmergencyContactsSettings";
import { StatCardSkeleton, TableSkeleton } from "@/components/ui/Skeleton";
import { tactilePressProps } from "@/lib/gsap";
import { toast } from "sonner";
import { getKnowledgeBaseCounts, KnowledgeBaseStats } from "@/components/admin/knowledge-base/KnowledgeBaseStats";
import type {
  DocumentCategory,
  DocumentFiltersState,
  DocumentFormValues,
  DocumentSortKey,
  DocumentStatus,
  KnowledgeDocument,
  SortOrder,
} from "@/types/document";

const pageSize = 8;

const defaultFilters: DocumentFiltersState = {
  search: "",
  category: "All",
  status: "All",
};

export function KnowledgeBaseManagement() {
  const [documents, setDocuments] = useState<KnowledgeDocument[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [qdrantEnabled, setQdrantEnabled] = useState(true);
  const [businessId, setBusinessId] = useState("");
  const [filters, setFilters] = useState<DocumentFiltersState>(defaultFilters);
  const [sortKey, setSortKey] = useState<DocumentSortKey>("lastUpdated");
  const [sortOrder, setSortOrder] = useState<SortOrder>("desc");
  const [currentPage, setCurrentPage] = useState(1);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [uploadCategory, setUploadCategory] = useState<DocumentCategory>("General Documents");
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [uploadError, setUploadError] = useState("");
  const [announcement, setAnnouncement] = useState("");
  const [documentToPreview, setDocumentToPreview] = useState<KnowledgeDocument | null>(null);
  const [documentToEdit, setDocumentToEdit] = useState<KnowledgeDocument | null>(null);
  const [documentToDelete, setDocumentToDelete] = useState<KnowledgeDocument | null>(null);
  const uploadTimerRef = useRef<number | null>(null);
  const objectUrlsRef = useRef(new Set<string>());

  useEffect(() => {
    let cancelled = false;
    api
      .get<{
        documents: BackendKnowledgeDocument[];
        qdrant_enabled?: boolean;
        business_id?: string;
      }>("/api/documents")
      .then((res) => {
        if (cancelled) return;
        setDocuments(mapDocuments(res.documents || []));
        if (typeof res.qdrant_enabled === "boolean") {
          setQdrantEnabled(res.qdrant_enabled);
        }
        if (res.business_id) {
          setBusinessId(res.business_id);
        }
        setLoadError("");
        setLoading(false);
      })
      .catch((err) => {
        if (cancelled) return;
        setLoadError(
          err instanceof Error
            ? err.message
            : "Could not load knowledge base documents.",
        );
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    const objectUrls = objectUrlsRef.current;
    const uploadTimer = uploadTimerRef.current;
    return () => {
      if (uploadTimer) {
        window.clearInterval(uploadTimer);
      }
      objectUrls.forEach((objectUrl) => URL.revokeObjectURL(objectUrl));
    };
  }, []);

  const filteredDocuments = useMemo(() => {
    const query = filters.search.trim().toLowerCase();
    return documents
      .filter((document) => {
        const matchesSearch =
          !query ||
          document.name.toLowerCase().includes(query) ||
          document.id.toLowerCase().includes(query);
        const matchesCategory =
          filters.category === "All" || document.category === filters.category;
        const matchesStatus =
          filters.status === "All" || document.status === filters.status;
        return matchesSearch && matchesCategory && matchesStatus;
      })
      .sort((first, second) => {
        const comparison = first[sortKey].localeCompare(second[sortKey]);
        return sortOrder === "asc" ? comparison : -comparison;
      });
  }, [documents, filters, sortKey, sortOrder]);

  const pageCount = Math.max(1, Math.ceil(filteredDocuments.length / pageSize));
  const visiblePage = Math.min(currentPage, pageCount);
  const pageDocuments = filteredDocuments.slice(
    (visiblePage - 1) * pageSize,
    visiblePage * pageSize,
  );
  const counts = getKnowledgeBaseCounts(documents);
  const latestUpdated = documents.reduce(
    (latest, document) => (document.lastUpdated > latest ? document.lastUpdated : latest),
    "",
  );

  const updateFilters = (updates: Partial<DocumentFiltersState>) => {
    setFilters((current) => ({ ...current, ...updates }));
    setCurrentPage(1);
  };

  const resetFilters = () => {
    setFilters(defaultFilters);
    setCurrentPage(1);
    toast.info("Filters cleared", { id: "kb-filters-reset" });
  };

  const selectCategory = (category: DocumentCategory) => {
    updateFilters({
      category: filters.category === category ? "All" : category,
    });
  };

  const changeSort = (key: DocumentSortKey) => {
    if (key === sortKey) {
      setSortOrder((current) => (current === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(key);
      setSortOrder("desc");
    }
  };

  const addSelectedFiles = (files: File[]) => {
    setUploadError("");
    setSelectedFiles((current) => [...current, ...files]);
  };

  const startUpload = async () => {
    if (!selectedFiles.length || uploading) return;

    const filesToUpload = selectedFiles;
    const category = uploadCategory;
    setUploadError("");
    setUploading(true);
    setUploadProgress(10);
    const uploadToastId = "kb-upload-index";
    const firstFileName = filesToUpload[0]?.name || "Document";
    toast.loading(
      filesToUpload.length === 1
        ? `Indexing '${firstFileName}' into Qdrant...`
        : `Indexing ${filesToUpload.length} PDFs into Qdrant...`,
      { id: uploadToastId },
    );

    try {
      const uploaded: KnowledgeDocument[] = [];
      const createdUrls: string[] = [];

      for (const [index, file] of filesToUpload.entries()) {
        const form = new FormData();
        if (businessId) {
          form.append("business_id", businessId);
        }
        form.append("category", category);
        form.append("file", file);

        const result = await api.upload<{
          message: string;
          doc_id?: string;
          filename: string;
          business_id: string;
          chunk_count: number;
          stored_count: number;
          document?: BackendKnowledgeDocument;
        }>("/api/documents/index", form);

        const objectUrl = URL.createObjectURL(file);
        createdUrls.push(objectUrl);
        objectUrlsRef.current.add(objectUrl);

        const uploadDate = getTodayDate();
        const mappedDoc = result.document
          ? { ...mapDocument(result.document), objectUrl }
          : {
              id: result.doc_id || `DOC-${String(Date.now() + index).slice(-6)}`,
              name: result.filename || file.name,
              fileType: "PDF" as const,
              sizeBytes: file.size,
              category,
              uploadDate,
              lastUpdated: uploadDate,
              status: "Active" as const,
              uploadedBy: "Admin",
              description: `Indexed ${result.chunk_count} chunks (${result.stored_count} stored).`,
              objectUrl,
            };
        uploaded.push(mappedDoc);

        setUploadProgress(
          Math.min(90, Math.round(((index + 1) / filesToUpload.length) * 90)),
        );
      }

      setDocuments((current) => [...uploaded, ...current]);
      setSelectedFiles([]);
      setCurrentPage(1);
      setUploadProgress(100);
      setAnnouncement(
        `${uploaded.length} PDF ${uploaded.length === 1 ? "document was" : "documents were"} indexed into the knowledge base.`,
      );
      toast.success("Document indexed and active for AI Receptionist", {
        id: uploadToastId,
      });
      window.setTimeout(() => {
        setUploadOpen(false);
        setUploadProgress(0);
      }, 400);
    } catch (error) {
      setUploadProgress(0);
      const msg =
        error instanceof Error
          ? `Upload failed: ${error.message}`
          : "The selected PDFs could not be indexed.";
      setUploadError(msg);
      toast.error("Failed to index document", {
        id: uploadToastId,
        description: msg,
      });
    } finally {
      setUploading(false);
    }
  };

  const updateDocumentStatus = async (
    document: KnowledgeDocument,
    status: DocumentStatus,
  ) => {
    const previous = document.status;
    setLoadError("");
    setDocuments((current) =>
      current.map((item) =>
        item.id === document.id
          ? { ...item, status, lastUpdated: getTodayDate() }
          : item,
      ),
    );
    try {
      const res = await api.patch<{ document: BackendKnowledgeDocument }>(
        `/api/documents/${document.id}`,
        { status },
      );
      const mapped = mapDocument(res.document);
      setDocuments((current) =>
        current.map((item) =>
          item.id === document.id ? { ...mapped, objectUrl: item.objectUrl } : item,
        ),
      );
      setAnnouncement(`${document.name} status changed to ${status}.`);
    } catch (err) {
      setDocuments((current) =>
        current.map((item) =>
          item.id === document.id ? { ...item, status: previous } : item,
        ),
      );
      setLoadError(
        err instanceof Error ? err.message : "Could not update document status.",
      );
    }
  };

  const saveDocument = async (values: DocumentFormValues) => {
    if (!documentToEdit) return;
    setLoadError("");
    try {
      const res = await api.patch<{ document: BackendKnowledgeDocument }>(
        `/api/documents/${documentToEdit.id}`,
        {
          name: values.name,
          category: values.category,
          description: values.description,
        },
      );
      const mapped = mapDocument(res.document);
      setDocuments((current) =>
        current.map((document) =>
          document.id === documentToEdit.id
            ? { ...mapped, objectUrl: document.objectUrl }
            : document,
        ),
      );
      setAnnouncement(`${mapped.name} details were updated.`);
      setDocumentToEdit(null);
    } catch (err) {
      setLoadError(
        err instanceof Error ? err.message : "Could not update document.",
      );
    }
  };

  const confirmDelete = async () => {
    if (!documentToDelete) return;
    const target = documentToDelete;
    setLoadError("");
    try {
      await api.delete(`/api/documents/${target.id}`);
      if (target.objectUrl) {
        URL.revokeObjectURL(target.objectUrl);
        objectUrlsRef.current.delete(target.objectUrl);
      }
      setDocuments((current) =>
        current.filter((document) => document.id !== target.id),
      );
      setAnnouncement(`${target.name} was removed from the knowledge base.`);
      toast.success("Document removed from knowledge base", {
        id: `kb-delete-${target.id}`,
      });
      setDocumentToDelete(null);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Could not delete document.";
      setLoadError(msg);
      toast.error(msg, { id: "kb-delete-error" });
      setDocumentToDelete(null);
    }
  };

  const downloadDocument = (document: KnowledgeDocument) => {
    if (!document.objectUrl) {
      setAnnouncement(
        `Preview/download of the original binary PDF is only available in the session it was uploaded.`,
      );
      return;
    }

    const link = window.document.createElement("a");
    link.href = document.objectUrl;
    link.download = document.name;
    window.document.body.appendChild(link);
    link.click();
    link.remove();
    setAnnouncement(`Download started for ${document.name}.`);
  };

  return (
    <div className="space-y-6">
      <header className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
        <div>
          <nav aria-label="Breadcrumb" className="mb-2 flex items-center gap-1.5">
            <Link
              className="inline-flex items-center gap-1 text-xs text-muted transition-colors hover:text-secondary"
              href="/admin/dashboard"
            >
              <House aria-hidden="true" size={13} />
              Dashboard
            </Link>
            <ChevronRight aria-hidden="true" className="text-muted" size={13} />
            <span aria-current="page" className="text-xs font-medium text-text">
              Knowledge Base
            </span>
          </nav>
          <h1 className="text-2xl font-semibold text-primary">
            Knowledge base
          </h1>
          <p className="mt-1 text-sm text-muted">
            Manage hospital documents and information used by the AI receptionist.
          </p>
        </div>
        <button
          className="inline-flex h-10 items-center justify-center gap-2 self-start rounded-md bg-[#2A7B67] px-4 text-sm font-medium text-white transition-colors hover:bg-[#216353] sm:self-auto"
          onClick={() => setUploadOpen(true)}
          type="button"
          {...tactilePressProps}
        >
          <Plus aria-hidden="true" size={17} />
          Add Document
        </button>
      </header>

      {announcement && (
        <p
          aria-atomic="true"
          aria-live="polite"
          className="fixed bottom-5 right-5 z-40 max-w-[calc(100vw-2.5rem)] rounded-md border border-border bg-white px-4 py-3 text-sm font-medium text-text shadow-lg"
          role="status"
        >
          {announcement}
        </p>
      )}

      {loadError && (
        <p
          className="rounded-md border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
          role="alert"
        >
          {loadError}
        </p>
      )}
      {loading ? (
        <div className="space-y-6">
          <StatCardSkeleton count={4} />
          <TableSkeleton rows={6} showAvatar={false} />
        </div>
      ) : (
        <>

      <KnowledgeBaseStats documents={documents} />
      <KnowledgeBaseOverview
        activeDocuments={counts.active}
        businessId={businessId}
        lastUpdated={latestUpdated ? formatDate(latestUpdated) : "No documents"}
        qdrantEnabled={qdrantEnabled}
      />

      <EmergencyContactsSettings />

      {uploadOpen && (
        <DocumentUpload
          selectedFiles={selectedFiles}
          category={uploadCategory}
          uploading={uploading}
          progress={uploadProgress}
          errorMessage={uploadError}
          onAddFiles={addSelectedFiles}
          onRemoveFile={(index) =>
            setSelectedFiles((current) => current.filter((_, fileIndex) => fileIndex !== index))
          }
          onCategoryChange={setUploadCategory}
          onStartUpload={startUpload}
          onClose={() => setUploadOpen(false)}
        />
      )}

      <DocumentCategories
        documents={documents}
        selectedCategory={filters.category}
        onSelect={selectCategory}
      />

      <section aria-label="Knowledge document management" className="space-y-4">
        <div>
          <h2 className="text-lg font-semibold text-primary">Document library</h2>
          <p className="mt-1 text-sm text-muted">
            Search, organize and manage indexed hospital knowledge documents.
          </p>
        </div>
        <DocumentFilters
          filters={filters}
          onChange={updateFilters}
          onReset={resetFilters}
        />
        <DocumentTable
          documents={pageDocuments}
          currentPage={visiblePage}
          pageCount={pageCount}
          pageSize={pageSize}
          sortKey={sortKey}
          sortOrder={sortOrder}
          totalDocuments={filteredDocuments.length}
          onPageChange={setCurrentPage}
          onSort={changeSort}
          onView={setDocumentToPreview}
          onEdit={setDocumentToEdit}
          onDelete={setDocumentToDelete}
          onDownload={downloadDocument}
          onStatusChange={updateDocumentStatus}
          onReset={resetFilters}
        />
      </section>

      {documentToPreview && (
        <DocumentPreview
          document={documentToPreview}
          onClose={() => setDocumentToPreview(null)}
        />
      )}
      {documentToEdit && (
        <DocumentFormDialog
          document={documentToEdit}
          onClose={() => setDocumentToEdit(null)}
          onSave={saveDocument}
        />
      )}
      {documentToDelete && (
        <DeleteDocumentDialog
          document={documentToDelete}
          onClose={() => setDocumentToDelete(null)}
          onConfirm={confirmDelete}
        />
      )}
        </>
      )}
    </div>
  );
}

function getTodayDate() {
  const date = new Date();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

function formatDate(date: string) {
  const [year, month, day] = date.split("-").map(Number);
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    timeZone: "UTC",
  }).format(new Date(Date.UTC(year, month - 1, day)));
}
