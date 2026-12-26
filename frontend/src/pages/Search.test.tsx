import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi, beforeEach } from "vitest";
import Search from "./Search";

const mockPost = vi.hoisted(() => vi.fn());
const mockDelete = vi.hoisted(() => vi.fn());
const mockPatch = vi.hoisted(() => vi.fn());
vi.mock("axios", () => ({
  default: { post: mockPost, delete: mockDelete, patch: mockPatch },
}));

beforeEach(() => {
  vi.clearAllMocks();
});

describe("Search page", () => {
  it("renders the search bar", () => {
    render(<Search />);
    expect(
      screen.getByPlaceholderText(/sunset over mountains/i),
    ).toBeInTheDocument();
  });

  it("renders results after a successful search", async () => {
    mockPost.mockResolvedValue({
      data: [
        { id: "photo-1", filename: "sunset.jpg", score: 0.95 },
        { id: "photo-2", filename: "mountain.jpg", score: 0.82 },
      ],
    });
    render(<Search />);

    await userEvent.type(
      screen.getByPlaceholderText(/sunset over mountains/i),
      "sunset",
    );
    await userEvent.click(screen.getByRole("button", { name: /^search$/i }));

    await waitFor(() => {
      expect(screen.getByAltText("sunset.jpg")).toBeInTheDocument();
      expect(screen.getByAltText("mountain.jpg")).toBeInTheDocument();
    });
  });

  it("shows a Del label on the delete button, not an X", async () => {
    mockPost.mockResolvedValue({
      data: [{ id: "photo-1", filename: "sunset.jpg", score: 0.95 }],
    });
    render(<Search />);

    await userEvent.type(
      screen.getByPlaceholderText(/sunset over mountains/i),
      "sunset",
    );
    await userEvent.click(screen.getByRole("button", { name: /^search$/i }));

    await waitFor(() => screen.getByAltText("sunset.jpg"));
    expect(screen.getByTitle("Delete photo")).toHaveTextContent("Del");
  });

  it("shows no-results message when search returns empty", async () => {
    mockPost.mockResolvedValue({ data: [] });
    render(<Search />);

    await userEvent.type(
      screen.getByPlaceholderText(/sunset over mountains/i),
      "nothing",
    );
    await userEvent.click(screen.getByRole("button", { name: /^search$/i }));

    await waitFor(() => {
      expect(screen.getByText(/no results/i)).toBeInTheDocument();
    });
  });

  it("triggers search on Enter keypress", async () => {
    mockPost.mockResolvedValue({ data: [] });
    render(<Search />);

    await userEvent.type(
      screen.getByPlaceholderText(/sunset over mountains/i),
      "mountains{Enter}",
    );

    await waitFor(() => {
      expect(mockPost).toHaveBeenCalledWith("/api/photos/search", {
        query: "mountains",
        mode: "semantic",
      });
    });
  });

  it("sends mode: keyword and renders results without a score badge when keyword mode is selected", async () => {
    mockPost.mockResolvedValue({
      data: [
        {
          id: "photo-1",
          filename: "party.jpg",
          caption: "Alex's birthday party",
        },
      ],
    });
    render(<Search />);

    await userEvent.click(
      screen.getByRole("button", { name: /search by keyword/i }),
    );
    await userEvent.type(
      screen.getByPlaceholderText(/sunset over mountains/i),
      "Alex",
    );
    await userEvent.click(screen.getByRole("button", { name: /^search$/i }));

    await waitFor(() => {
      expect(mockPost).toHaveBeenCalledWith("/api/photos/search", {
        query: "Alex",
        mode: "keyword",
      });
      expect(screen.getByAltText("party.jpg")).toBeInTheDocument();
    });
    expect(screen.queryByTitle("Match strength")).not.toBeInTheDocument();
  });

  it("shows Confirm? button after first delete click", async () => {
    mockPost.mockResolvedValue({
      data: [{ id: "photo-1", filename: "sunset.jpg", score: 0.95 }],
    });
    render(<Search />);

    await userEvent.type(
      screen.getByPlaceholderText(/sunset over mountains/i),
      "sunset",
    );
    await userEvent.click(screen.getByRole("button", { name: /^search$/i }));
    await waitFor(() => screen.getByAltText("sunset.jpg"));

    await userEvent.click(screen.getByTitle("Delete photo"));
    expect(screen.getByText("Confirm?")).toBeInTheDocument();
  });

  it("removes photo from results after confirmed delete", async () => {
    mockPost.mockResolvedValue({
      data: [{ id: "photo-1", filename: "sunset.jpg", score: 0.95 }],
    });
    mockDelete.mockResolvedValue({});
    render(<Search />);

    await userEvent.type(
      screen.getByPlaceholderText(/sunset over mountains/i),
      "sunset",
    );
    await userEvent.click(screen.getByRole("button", { name: /^search$/i }));
    await waitFor(() => screen.getByAltText("sunset.jpg"));

    await userEvent.click(screen.getByTitle("Delete photo"));
    await userEvent.click(screen.getByText("Confirm?"));

    await waitFor(() => {
      expect(screen.queryByAltText("sunset.jpg")).not.toBeInTheDocument();
    });
    expect(mockDelete).toHaveBeenCalledWith("/api/photos/photo-1");
  });

  it("opens a lightbox with the larger image and caption when a thumbnail is clicked", async () => {
    mockPost.mockResolvedValue({
      data: [
        {
          id: "photo-1",
          filename: "sunset.jpg",
          caption: "a sunset over the ocean",
          score: 0.95,
        },
      ],
    });
    render(<Search />);

    await userEvent.type(
      screen.getByPlaceholderText(/sunset over mountains/i),
      "sunset",
    );
    await userEvent.click(screen.getByRole("button", { name: /^search$/i }));
    await waitFor(() => screen.getByAltText("sunset.jpg"));

    await userEvent.click(screen.getAllByAltText("sunset.jpg")[0]);

    expect(screen.getAllByAltText("sunset.jpg")).toHaveLength(2);
    expect(screen.getByText("a sunset over the ocean")).toBeInTheDocument();
    expect(screen.getAllByText("95%")).toHaveLength(2);
  });

  it("closes the lightbox on Escape", async () => {
    mockPost.mockResolvedValue({
      data: [
        {
          id: "photo-1",
          filename: "sunset.jpg",
          caption: "a sunset over the ocean",
          score: 0.95,
        },
      ],
    });
    render(<Search />);

    await userEvent.type(
      screen.getByPlaceholderText(/sunset over mountains/i),
      "sunset",
    );
    await userEvent.click(screen.getByRole("button", { name: /^search$/i }));
    await waitFor(() => screen.getByAltText("sunset.jpg"));

    await userEvent.click(screen.getAllByAltText("sunset.jpg")[0]);
    expect(screen.getAllByAltText("sunset.jpg")).toHaveLength(2);

    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.getAllByAltText("sunset.jpg")).toHaveLength(1);
  });

  it("deletes the photo from within the lightbox and closes it", async () => {
    mockPost.mockResolvedValue({
      data: [
        {
          id: "photo-1",
          filename: "sunset.jpg",
          caption: "a sunset over the ocean",
          score: 0.95,
        },
      ],
    });
    mockDelete.mockResolvedValue({});
    render(<Search />);

    await userEvent.type(
      screen.getByPlaceholderText(/sunset over mountains/i),
      "sunset",
    );
    await userEvent.click(screen.getByRole("button", { name: /^search$/i }));
    await waitFor(() => screen.getByAltText("sunset.jpg"));

    await userEvent.click(screen.getAllByAltText("sunset.jpg")[0]);
    const deleteButtons = screen.getAllByTitle("Delete photo");
    await userEvent.click(deleteButtons[deleteButtons.length - 1]);
    const confirmButtons = screen.getAllByText("Confirm?");
    await userEvent.click(confirmButtons[confirmButtons.length - 1]);

    await waitFor(() => {
      expect(screen.queryByAltText("sunset.jpg")).not.toBeInTheDocument();
    });
  });

  it("edits a caption from the lightbox and keeps the change after reopening", async () => {
    mockPost.mockResolvedValue({
      data: [
        {
          id: "photo-1",
          filename: "sunset.jpg",
          caption: "a sunset over the ocean",
          score: 0.95,
        },
      ],
    });
    mockPatch.mockResolvedValue({
      data: { id: "photo-1", caption: "Sunset at the beach house" },
    });
    render(<Search />);

    await userEvent.type(
      screen.getByPlaceholderText(/sunset over mountains/i),
      "sunset",
    );
    await userEvent.click(screen.getByRole("button", { name: /^search$/i }));
    await waitFor(() => screen.getByAltText("sunset.jpg"));

    await userEvent.click(screen.getAllByAltText("sunset.jpg")[0]);
    await userEvent.click(screen.getByTitle("Edit caption"));

    const textboxes = screen.getAllByRole("textbox");
    const textarea = textboxes[textboxes.length - 1];
    await userEvent.clear(textarea);
    await userEvent.type(textarea, "Sunset at the beach house");
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));

    await waitFor(() => {
      expect(mockPatch).toHaveBeenCalledWith("/api/photos/photo-1", {
        caption: "Sunset at the beach house",
      });
      expect(screen.getByText("Sunset at the beach house")).toBeInTheDocument();
    });

    fireEvent.keyDown(window, { key: "Escape" });
    await userEvent.click(screen.getAllByAltText("sunset.jpg")[0]);
    expect(screen.getByText("Sunset at the beach house")).toBeInTheDocument();
  });

  it("keeps a missing result available for delete retries", async () => {
    mockPost.mockResolvedValue({
      data: [{ id: "photo-1", filename: "sunset.jpg" }],
    });
    mockDelete
      .mockRejectedValueOnce({ response: { status: 429 } })
      .mockRejectedValueOnce({ response: { status: 404 } });
    render(<Search />);
    await userEvent.type(screen.getByRole("textbox"), "sunset{Enter}");
    fireEvent.error(await screen.findByAltText("sunset.jpg"));

    await userEvent.click(screen.getByTitle("Delete photo"));
    await userEvent.click(screen.getByText("Confirm?"));
    expect(await screen.findByText(/in one minute/i)).toBeInTheDocument();
    expect(screen.getByText(/image unavailable/i)).toBeInTheDocument();

    await userEvent.click(screen.getByTitle("Delete photo"));
    await userEvent.click(screen.getByText("Confirm?"));
    expect(await screen.findByText(/no results/i)).toBeInTheDocument();
    expect(screen.queryByText(/in one minute/i)).not.toBeInTheDocument();
  });

  it("keeps a caption draft when a pending search returns the open photo", async () => {
    const photo = { id: "1", filename: "sunset.jpg" };
    let finish!: () => void;
    const pending = new Promise((resolve) => {
      finish = () => resolve({ data: [{ ...photo, score: 0.8 }] });
    });
    mockPost
      .mockResolvedValueOnce({ data: [photo] })
      .mockReturnValueOnce(pending);
    render(<Search />);
    await userEvent.type(screen.getByRole("textbox"), "sunset{Enter}");
    await userEvent.click(screen.getByRole("button", { name: "Search" }));
    await userEvent.click(screen.getByAltText(photo.filename));
    await userEvent.click(screen.getByTitle("Edit caption"));
    await userEvent.type(screen.getAllByRole("textbox")[1], "Draft");

    finish();
    await screen.findAllByTitle("Match strength");
    expect(screen.getByDisplayValue("Draft")).toBeInTheDocument();
  });

  it("shows errors after a pending search replaces an open photo", async () => {
    let finish!: () => void;
    const pending = new Promise((resolve) => {
      finish = () => resolve({ data: [] });
    });
    mockPost
      .mockResolvedValueOnce({ data: [{ id: "1", filename: "old.jpg" }] })
      .mockReturnValueOnce(pending)
      .mockRejectedValueOnce({ response: { status: 429 } });
    render(<Search />);
    await userEvent.type(screen.getByRole("textbox"), "sunset{Enter}");
    const photo = await screen.findByAltText("old.jpg");
    const search = screen.getByRole("button", { name: "Search" });
    await userEvent.click(search);
    await userEvent.click(photo);
    expect(screen.getAllByAltText("old.jpg")).toHaveLength(2);
    finish();
    await screen.findByText(/no results/i);
    await userEvent.click(search);
    expect(await screen.findByText(/in one minute/i)).toBeInTheDocument();
  });

  it("explains when to retry a throttled search", async () => {
    mockPost.mockRejectedValueOnce({ response: { status: 429 } });
    render(<Search />);
    await userEvent.type(screen.getByRole("textbox"), "sunset{Enter}");
    expect(await screen.findByText(/in one minute/i)).toBeInTheDocument();
  });
});
