"""Invented suppliers and the goods they sell. Used only to make synthetic samples."""

from dataclasses import dataclass
from decimal import Decimal

from make_proof_samples import make_gstin


@dataclass(frozen=True)
class Item:
    shop_code: str
    supplier_code: str
    shop_name: str
    supplier_name: str
    other_wording: str  # a second wording the supplier sometimes uses
    hsn: str
    unit: str
    price: Decimal
    tax_rate: Decimal


@dataclass(frozen=True)
class Supplier:
    key: str
    name: str
    address: str
    gstin: str
    prefix: str  # start of its invoice numbers
    layout: str
    items: tuple[Item, ...]
    freight: Decimal | None = None
    prints_codes: bool = True
    gives_discounts: bool = False

    @property
    def interstate(self) -> bool:
        return not self.gstin.startswith("29")  # the shop is in Karnataka, state code 29


def make_items(letter: str, rows: str) -> tuple[Item, ...]:
    """Read lines of: shop name | supplier name | other wording | HSN | unit | price | tax."""
    items = []
    for number, row in enumerate(rows.strip().splitlines(), 1):
        name, printed, other, hsn, unit, price, tax = [part.strip() for part in row.split("|")]
        items.append(
            Item(
                shop_code=f"SH-{letter}{number:02}",
                supplier_code=f"{letter}{letter}-{100 + number * 7}",
                shop_name=name,
                supplier_name=printed,
                other_wording=other,
                hsn=hsn,
                unit=unit,
                price=Decimal(price),
                tax_rate=Decimal(tax),
            )
        )
    return tuple(items)


GROCERY = """
Toor dal 1 kg | Toor Dal 1 kg pouch | ARHAR DAL PCH 1KG | 0713 | PCS | 142.00 | 5
Sunflower oil 1 L | Sunflower Oil 1 L | SF OIL REFND 1LTR | 1512 | PCS | 156.50 | 5
Glucose biscuit 800 g | Glucose Biscuit 800 g | GLUCO BISC 800GM | 1905 | PCS | 48.00 | 5
Glucose biscuit 500 g | Glucose Biscuit 500 g | GLUCO BISC 500GM | 1905 | PCS | 31.00 | 5
Washing powder 1 kg | Washing Powder 1 kg | WASH PWD 1KG | 3402 | PCS | 92.00 | 18
Moong dal 500 g | Moong Dal 500 g pouch | MUNG DAL PCH 500G | 0713 | PCS | 71.50 | 5
Table salt 1 kg | Table Salt 1 kg | IODISED SALT 1KG | 2501 | PCS | 22.00 | 0
Sugar 5 kg | Sugar 5 kg bag | SUGAR S30 5KG | 1701 | BAG | 228.00 | 5
"""
WHOLESALE = """
Basmati rice 5 kg | BASMATI RICE PREM 5KG | RICE BASMATI P 5K | 1006 | BAG | 548.00 | 5
Sona masoori rice 25 kg | SONA MASOORI 25KG | S/MASOORI RICE 25K | 1006 | BAG | 1325.00 | 0
Strong tea 500 g | TEA DUST STRONG 500GM | STRONG TEA DST 1/2KG | 0902 | PKT | 214.75 | 5
Strong tea 250 g | TEA DUST STRONG 250GM | STRONG TEA DST 1/4KG | 0902 | PKT | 109.25 | 5
Sandal soap pack of 4 | TOILET SOAP SANDAL 4X100GM | SANDAL SOAP 4PK | 3401 | PKT | 138.00 | 5
Citrus floor cleaner 975 ml | FLOOR CLNR CITRUS 975ML | CITRUS FLR CLEAN 975 | 3402 | BTL | 168.40 | 18
Pine floor cleaner 975 ml | FLOOR CLNR PINE 975ML | PINE FLR CLEAN 975 | 3402 | BTL | 168.40 | 18
Mogra incense 120 sticks | AGARBATTI MOGRA 120 STK | MOGRA INCENSE 120S | 3307 | BOX | 46.10 | 5
LED bulb 9 W | LED BULB 9W B22 | BULB LED 9 WATT | 8539 | PCS | 71.00 | 18
"""
BAKERY = """
Rusk 300 g | Suji rusk, 300 g packet | Rusk toast 300 g | 1905 | PKT | 42.50 | 5
Cream wafer 75 g | Orange cream wafer, 75 g | Wafer orange 75 g | 1905 | PKT | 26.00 | 5
Salted cracker 200 g | Salted cracker, 200 g | Cracker biscuit salt 200 g | 1905 | PKT | 33.75 | 5
Fruit cake 250 g | Fruit cake slice pack, 250 g | Cake fruit 250 g | 1905 | PKT | 78.00 | 5
Potato chips 90 g | Potato chips classic, 90 g | Chips plain salted 90 g | 2005 | PKT | 36.00 | 5
Mixture 400 g | South mixture, 400 g | Namkeen mixture 400 g | 2106 | PKT | 88.50 | 5
"""
HARDWARE = "\n".join(
    f"{name} {size} | {name} {size} | {size.upper()} {name.upper()} STD | {hsn} | PCS | {base + step * extra} | 18"
    for name, hsn, base, extra in [
        ("Steel hook", "7326", 18, 7),
        ("Plastic mug", "3924", 24, 9),
        ("Cloth rope", "5607", 35, 12),
        ("Door mat", "5705", 85, 30),
        ("Hand brush", "9603", 28, 11),
        ("Storage tin", "7310", 96, 34),
        ("Candle pack", "3406", 30, 14),
        ("Paper roll", "4818", 40, 16),
        ("Bin liner", "3923", 45, 18),
    ]
    for step, size in enumerate(["small", "medium", "large", "extra large", "jumbo"])
)
SPICES = """
Chilli powder 500 g | Chilli Powder 500 g | Mirchi Pwdr 500 g | 0904 | PKT | 168.00 | 5
Turmeric powder 200 g | Turmeric Powder 200 g | Haldi Pwdr 200 g | 0910 | PKT | 58.50 | 5
Coriander seed 1 kg | Coriander Seed 1 kg | Dhania Whole 1 kg | 0909 | PKT | 187.00 | 5
Black pepper 100 g | Black Pepper 100 g | Kali Mirch 100 g | 0904 | PKT | 112.25 | 5
Cumin seed 200 g | Cumin Seed 200 g | Jeera Whole 200 g | 0909 | PKT | 96.00 | 5
Mustard seed 500 g | Mustard Seed 500 g | Rai Small 500 g | 1207 | PKT | 64.75 | 5
Garam masala 100 g | Garam Masala 100 g | Garam Mix 100 g | 0910 | PKT | 74.00 | 5
"""
DRINKS = """
Mango drink 1 L | Mango Fruit Drink 1L | MNG DRINK 1000ML | 2202 | BTL | 62.00 | 5
Lemon soda 750 ml | Lemon Soda 750ml | LMN SODA 750 | 2202 | BTL | 34.00 | 40
Drinking water 1 L | Packaged Water 1L | WATER BTL 1LTR | 2201 | BTL | 14.50 | 5
Orange squash 700 ml | Orange Squash 700ml | ORG SQUASH 700 | 2106 | BTL | 118.00 | 5
Coconut water 200 ml | Tender Coconut Water 200ml | COCO WATER 200 | 2009 | PCS | 41.00 | 5
Cold coffee 180 ml | Cold Coffee 180ml | CLD COFFEE 180 | 2202 | PCS | 32.50 | 5
"""
CARE = """
Coconut hair oil 200 ml | COCONUT HAIR OIL 200 ML | HAIR OIL COCO 200 | 3305 | BTL | 92.40 | 5
Mint toothpaste 150 g | TOOTHPASTE MINT 150 G | MINT PASTE 150 | 3306 | PCS | 84.00 | 5
Soft toothbrush | TOOTHBRUSH SOFT ADULT | BRUSH TOOTH SFT | 9603 | PCS | 21.50 | 5
Herbal shampoo 340 ml | SHAMPOO HERBAL 340 ML | HERB SHAMPOO 340 | 3305 | BTL | 176.00 | 5
Hand wash 250 ml | HAND WASH NEEM 250 ML | NEEM HANDWSH 250 | 3401 | BTL | 68.25 | 18
Talcum powder 300 g | TALCUM POWDER ROSE 300 G | ROSE TALC 300 | 3304 | PCS | 129.00 | 5
"""
DAIRY = """
Ghee 1 L | GHEE COW 1L TIN | COW GHEE TN 1L | 0405 | PCS | 598.00 | 5
Butter 500 g | BUTTER SALTED 500G | SLTD BUTTER 500 | 0405 | PCS | 262.00 | 5
Cheese slices 200 g | CHEESE SLICES 200G | SLICED CHEESE 200 | 0406 | PKT | 134.50 | 5
Milk powder 500 g | MILK POWDER 500G | SKIMMED MLK PDR 500 | 0402 | PKT | 236.00 | 5
Condensed milk 380 g | CONDENSED MILK 380G | SWT COND MLK 380 | 0402 | PCS | 128.00 | 5
"""

SUPPLIERS = {
    supplier.key: supplier
    for supplier in [
        Supplier(
            "grocery",
            "Zentari Foods Distributors",
            "Plot 7, Marigold Estate, Mysuru, Karnataka. Ph 00000 11122",
            make_gstin("29", "XQVF", "3105", "K"),
            "ZFD/26-27/",
            "classic",
            make_items("G", GROCERY),
        ),
        Supplier(
            "wholesale",
            "Brindavale Wholesale Traders",
            "Godown 3-B, Old Mill Road, Hubballi, Karnataka. Ph 00000 33344",
            make_gstin("29", "WXYB", "7716", "R"),
            "BWT-2627-",
            "busy",
            make_items("W", WHOLESALE),
            freight=Decimal("350.00"),
            gives_discounts=True,
        ),
        Supplier(
            "bakery",
            "Olivane Bakehouse",
            "21 Jasmine Cross, Tumakuru, Karnataka. Ph 00000 77001",
            make_gstin("29", "QLVO", "2290", "T"),
            "OB",
            "plain",
            make_items("B", BAKERY),
            prints_codes=False,
        ),
        Supplier(
            "hardware",
            "Stonequill Home Supplies",
            "Shed 12, Banyan Yard, Bengaluru, Karnataka. Ph 00000 60906",
            make_gstin("29", "SQHS", "5583", "A"),
            "SHS/2026/",
            "boxed",
            make_items("H", HARDWARE),
        ),
        Supplier(
            "spices",
            "Pallavar Spice Mills",
            "82 Tamarind Lane, Madurai, Tamil Nadu. Ph 00000 55566",
            make_gstin("33", "VKJP", "9043", "D"),
            "PSM/",
            "classic",
            make_items("S", SPICES),
        ),
        Supplier(
            "drinks",
            "Neerfall Beverages",
            "5 Canal View, Davanagere, Karnataka. Ph 00000 20220",
            make_gstin("29", "NRXN", "6402", "C"),
            "NB-",
            "boxed",
            make_items("D", DRINKS),
            freight=Decimal("180.00"),
        ),
        # The last two layouts appear only in the test set.
        Supplier(
            "care",
            "Velmora Personal Care Agency",
            "Unit 9, Teak Arcade, Pune, Maharashtra. Ph 00000 81818",
            make_gstin("27", "VPQV", "1174", "F"),
            "VPC2627",
            "wide",
            make_items("C", CARE),
            gives_discounts=True,
        ),
        Supplier(
            "dairy",
            "Dhavala Dairy Depot",
            "Cold Store 2, Ring Road, Mandya, Karnataka. Ph 00000 45454",
            make_gstin("29", "DWDD", "8831", "P"),
            "DD/",
            "till",
            make_items("Y", DAIRY),
        ),
    ]
}
