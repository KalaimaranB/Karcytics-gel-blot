"""Published work Gel & Blot's methods are built on.

Every entry was checked against Crossref on 2026-10-23. Add new entries the
same way, never from memory (OVERHAUL_PLAN.md §3 rule 7). Stage methods
name these by key in their ``citations`` attribute.
"""

from karcytics_sdk.plugin.citations import Citation, register

CITATIONS = (
    Citation(
        key="otsu1979",
        authors=("Otsu, N.",),
        title="A Threshold Selection Method from Gray-Level Histograms",
        year=1979,
        venue="IEEE Transactions on Systems, Man, and Cybernetics",
        volume="9(1)",
        pages="62–66",
        doi="10.1109/TSMC.1979.4310076",
    ),
    Citation(
        key="scipy2020",
        authors=(
            "Virtanen, P.",
            "Gommers, R.",
            "Oliphant, T. E.",
            "Haberland, M.",
            "Reddy, T.",
            "Cournapeau, D.",
            "Burovski, E.",
            "Peterson, P.",
            "Weckesser, W.",
            "Bright, J.",
            "van der Walt, S. J.",
            "Brett, M.",
            "Wilson, J.",
            "Millman, K. J.",
            "Mayorov, N.",
            "Nelson, A. R. J.",
            "Jones, E.",
            "Kern, R.",
            "Larson, E.",
            "Carey, C. J.",
            "Polat, İ.",
            "Feng, Y.",
            "Moore, E. W.",
            "VanderPlas, J.",
            "Laxalde, D.",
            "Perktold, J.",
            "Cimrman, R.",
            "Henriksen, I.",
            "Quintero, E. A.",
            "Harris, C. R.",
            "Archibald, A. M.",
            "Ribeiro, A. H.",
            "Pedregosa, F.",
            "van Mulbregt, P.",
            "SciPy 1.0 Contributors",
        ),
        title="SciPy 1.0: fundamental algorithms for scientific computing in Python",
        year=2020,
        venue="Nature Methods",
        volume="17(3)",
        pages="261–272",
        doi="10.1038/s41592-019-0686-2",
    ),
    Citation(
        key="skimage2014",
        authors=(
            "van der Walt, S.",
            "Schönberger, J. L.",
            "Nunez-Iglesias, J.",
            "Boulogne, F.",
            "Warner, J. D.",
            "Yager, N.",
            "Gouillart, E.",
            "Yu, T.",
        ),
        title="scikit-image: image processing in Python",
        year=2014,
        venue="PeerJ",
        volume="2",
        pages="e453",
        doi="10.7717/peerj.453",
    ),
)

register(*CITATIONS)
