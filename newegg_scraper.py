"""
Newegg Laptop Scraper - Production Version
Extracts product data with deduplication, timestamps, and enhanced metadata
"""

import time
import random
import re
from datetime import datetime
from typing import List, Dict, Optional, Set
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException
from bs4 import BeautifulSoup
import pandas as pd
import undetected_chromedriver as uc


class NeweggLaptopScraper:
    """Scraper for Newegg laptop listings with anti-detection measures."""
    
    # Constants
    BASE_URL = "https://www.newegg.com/Laptops-Notebooks/SubCategory/ID-32"
    RATING_FILTER = "100167732 600136700"
    WAIT_TIMEOUT = 15
    VERSION = "1.0.0"
    
    def __init__(self, headless: bool = False):
        """Initialize scraper with undetected Chrome driver."""
        self.driver = self._setup_driver(headless)
        self.products: List[Dict] = []
        self.seen_urls: Set[str] = set()  # Track seen product URLs for deduplication
        self.scrape_start_time = datetime.now()
        
    def _setup_driver(self, headless: bool) -> uc.Chrome:
        """Configure undetected Chrome with stealth settings."""
        options = uc.ChromeOptions()
        
        if headless:
            options.add_argument('--headless=new')
        
        # Stealth configuration
        options.add_argument('--window-size=1920,1080')
        options.add_argument('--disable-blink-features=AutomationControlled')
        options.add_argument('--disable-dev-shm-usage')
        options.add_argument('--no-sandbox')
        options.add_argument(
            'user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
            'AppleWebKit/537.36 (KHTML, like Gecko) '
            'Chrome/122.0.0.0 Safari/537.36'
        )
        
        driver = uc.Chrome(options=options)
        return driver
    
    def _random_delay(self, min_sec: float = 2.0, max_sec: float = 4.0) -> None:
        """Add random delay to mimic human behavior."""
        time.sleep(random.uniform(min_sec, max_sec))
    
    def _safe_extract(self, element, selector: str, attribute: Optional[str] = None) -> Optional[str]:
        """Safely extract data from element with error handling."""
        try:
            found = element.select_one(selector)
            if found:
                return found.get(attribute) if attribute else found.get_text(strip=True)
            return None
        except Exception:
            return None
    
    def _clean_price(self, price_str: Optional[str]) -> Optional[float]:
        """Convert price string to float."""
        if not price_str:
            return None
        try:
            # Remove $, commas, and convert to float
            cleaned = price_str.replace('$', '').replace(',', '').strip()
            return float(cleaned)
        except (ValueError, AttributeError):
            return None
    
    def _extract_rating(self, element) -> Optional[float]:
        """Extract numeric rating from product card."""
        # Method 1: Try i-stars class (most common on Newegg)
        rating_elem = element.select_one('.item-rating i')
        if rating_elem:
            class_list = rating_elem.get('class', [])
            for cls in class_list:
                if 'rating-' in cls:
                    try:
                        rating_num = int(cls.replace('rating-', ''))
                        if rating_num <= 5:
                            return float(rating_num)
                        else:
                            return rating_num / 10.0
                    except ValueError:
                        pass
        
        # Method 2: Try data attribute
        rating_elem = element.select_one('.item-rating')
        if rating_elem:
            rating_val = rating_elem.get('data-rating')
            if rating_val:
                try:
                    return float(rating_val)
                except ValueError:
                    pass
        
        # Method 3: Try aria-label
        rating_elem = element.select_one('[aria-label*="Rating"]')
        if rating_elem:
            label = rating_elem.get('aria-label', '')
            try:
                match = re.search(r'(\d+\.?\d*)\s*out of', label)
                if match:
                    return float(match.group(1))
            except (ValueError, AttributeError):
                pass
        
        # Method 4: Look in title attribute
        rating_elem = element.select_one('.item-rating')
        if rating_elem:
            title = rating_elem.get('title', '')
            try:
                match = re.search(r'(\d+\.?\d*)', title)
                if match:
                    rating = float(match.group(1))
                    if rating <= 5:
                        return rating
                    else:
                        return rating / 10.0
            except (ValueError, AttributeError):
                pass
        
        return None
    
    def _extract_review_count(self, element) -> Optional[int]:
        """Extract number of reviews."""
        review_elem = element.select_one('.item-rating-num')
        if review_elem:
            text = review_elem.get_text(strip=True)
            try:
                num_str = ''.join(filter(str.isdigit, text))
                return int(num_str) if num_str else None
            except ValueError:
                return None
        return None
    
    def scrape_page(self, page_num: int = 1) -> List[Dict]:
        """
        Scrape a single page of laptop listings.
        
        Args:
            page_num: Page number to scrape (default: 1)
            
        Returns:
            List of product dictionaries
        """
        url = f"{self.BASE_URL}?N={self.RATING_FILTER}&page={page_num}"
        
        print(f"\n🔍 Scraping page {page_num}...")
        print(f"URL: {url}")
        
        try:
            self.driver.get(url)
            self._random_delay(3, 5)
            
            WebDriverWait(self.driver, self.WAIT_TIMEOUT).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, '.item-cell'))
            )
            
            self.driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
            self._random_delay(1, 2)
            
            soup = BeautifulSoup(self.driver.page_source, 'html.parser')
            product_cards = soup.select('.item-cell')
            
            print(f"Found {len(product_cards)} product cards")
            
            page_products = []
            duplicates = 0
            
            for idx, card in enumerate(product_cards, 1):
                try:
                    product = self._extract_product_data(card)
                    
                    # Check for duplicate URLs
                    if product.get('product_url') in self.seen_urls:
                        duplicates += 1
                        print(f"  🔄 Product {idx}: Skipped (duplicate)")
                        continue
                    
                    # Skip out-of-stock products
                    if product.get('availability') == 'OUT OF STOCK':
                        print(f"  ⏭️  Product {idx}: Skipped (out of stock)")
                        continue
                    
                    # Skip if rating is below 4 stars
                    rating = product.get('rating')
                    if rating and rating < 4.0:
                        print(f"  ⏭️  Product {idx}: Skipped (rating {rating} < 4.0)")
                        continue
                    
                    # Add timestamp
                    product['scraped_at'] = datetime.now().isoformat()
                    
                    # Mark URL as seen
                    self.seen_urls.add(product['product_url'])
                    
                    page_products.append(product)
                    print(f"  ✅ Product {idx}: {product['product_title'][:50]}...")
                    
                except Exception as e:
                    print(f"  ❌ Product {idx}: Error - {str(e)}")
                    continue
            
            self.products.extend(page_products)
            
            summary = f"\n✅ Extracted {len(page_products)} valid products from page {page_num}"
            if duplicates > 0:
                summary += f" ({duplicates} duplicates skipped)"
            print(summary)
            
            return page_products
            
        except TimeoutException:
            print(f"❌ Timeout loading page {page_num}")
            return []
        except Exception as e:
            print(f"❌ Error scraping page {page_num}: {str(e)}")
            return []

    def scrape_multiple_pages(self, num_pages: int = 5) -> List[Dict]:
        """
        Scrape multiple pages of laptop listings.
        
        Args:
            num_pages: Number of pages to scrape (default: 5)
            
        Returns:
            List of all product dictionaries
        """
        print(f"\n{'='*60}")
        print(f"🚀 Starting multi-page scrape: {num_pages} pages")
        print(f"⏰ Started at: {self.scrape_start_time.strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"{'='*60}")
        
        all_products = []
        
        for page in range(1, num_pages + 1):
            page_products = self.scrape_page(page_num=page)
            
            if not page_products:
                print(f"\n⚠️  No products found on page {page}. Stopping.")
                break
            
            all_products.extend(page_products)
            
            if page < num_pages:
                delay = random.uniform(3, 6)
                print(f"\n⏳ Waiting {delay:.1f}s before next page...")
                time.sleep(delay)
        
        scrape_duration = (datetime.now() - self.scrape_start_time).total_seconds()
        
        print(f"\n{'='*60}")
        print(f"✅ Scraping complete!")
        print(f"📊 Total products: {len(all_products)}")
        print(f"⏱️  Total runtime: {scrape_duration:.1f}s")
        print(f"🔄 Duplicates removed: {len(self.seen_urls) - len(all_products)}")
        print(f"{'='*60}")
        
        return all_products

    def _extract_product_data(self, card) -> Dict:
        """Extract all fields from a product card."""
        
        # Title
        title = self._safe_extract(card, '.item-title')
        
        # Current Price
        current_price_str = self._safe_extract(card, '.price-current strong')
        current_price = self._clean_price(current_price_str)
        
        # Original Price (if discounted)
        original_price_str = self._safe_extract(card, '.price-was')
        original_price = self._clean_price(original_price_str)
        
        # Rating
        rating = self._extract_rating(card)
        
        # Review Count
        review_count = self._extract_review_count(card)
        
        # Seller Name
        seller = self._safe_extract(card, '.item-brand')
        
        # Shipping Cost
        shipping = self._safe_extract(card, '.price-ship')
        if not shipping:
            shipping = "See details"
        
        # Availability
        promo = card.select_one('.item-promo')
        availability = "IN STOCK"
        if promo and 'out of stock' in promo.get_text().lower():
            availability = "OUT OF STOCK"
        
        # Product URL
        product_url = self._safe_extract(card, '.item-title', 'href')
        if product_url and not product_url.startswith('http'):
            product_url = f"https://www.newegg.com{product_url}"
        
        # Image URL
        image_url = self._safe_extract(card, '.item-img img', 'src')
        
        return {
            'product_title': title,
            'current_price': current_price,
            'original_price': original_price,
            'rating': rating,
            'review_count': review_count,
            'seller_name': seller,
            'shipping_cost': shipping,
            'availability': availability,
            'product_url': product_url,
            'image_url': image_url
        }
    
    def save_data(self, csv_path: str = 'newegg_laptops.csv', 
                  json_path: str = 'newegg_laptops.json') -> None:
        """Save scraped data to CSV and JSON with metadata."""
        if not self.products:
            print("⚠️  No data to save")
            return
        
        df = pd.DataFrame(self.products)
        
        # Reorder columns with scraped_at at the end
        cols = ['product_title', 'current_price', 'original_price', 'rating', 
                'review_count', 'seller_name', 'shipping_cost', 'availability',
                'product_url', 'image_url', 'scraped_at']
        df = df[cols]
        
        # Save CSV
        df.to_csv(csv_path, index=False, encoding='utf-8')
        print(f"\n💾 Saved {len(self.products)} products to {csv_path}")
        
        # Save JSON with metadata
        output_data = {
            'metadata': {
                'scraper_version': self.VERSION,
                'scrape_date': self.scrape_start_time.isoformat(),
                'total_products': len(self.products),
                'avg_rating': float(df['rating'].mean()),
                'avg_price': float(df['current_price'].mean()),
                'runtime_seconds': (datetime.now() - self.scrape_start_time).total_seconds()
            },
            'products': self.products
        }
        
        df_json = pd.DataFrame([output_data['metadata']])
        with open(json_path, 'w', encoding='utf-8') as f:
            import json
            json.dump(output_data, f, indent=2, ensure_ascii=False)
        
        print(f"💾 Saved {len(self.products)} products to {json_path}")
        
        # Display summary
        print("\n📊 Data Summary:")
        print(df.head(3).to_string(max_colwidth=50))
        print(f"\n   Total Products: {len(df)}")
        print(f"   Avg Rating: {df['rating'].mean():.2f}")
        print(f"   Avg Price: ${df['current_price'].mean():.2f}")
        print(f"   Scrape Date: {self.scrape_start_time.strftime('%Y-%m-%d %H:%M:%S')}")
    
    def close(self):
        """Clean up resources."""
        if self.driver:
            self.driver.quit()
            print("\n🔒 Browser closed")


def main():
    """Scrape multiple pages of Newegg laptops."""
    scraper = None
    try:
        scraper = NeweggLaptopScraper(headless=False)
        
        # Scrape 5 pages (change number as needed)
        scraper.scrape_multiple_pages(num_pages=5)
        
        # Save results
        scraper.save_data()
        
    except KeyboardInterrupt:
        print("\n⚠️  Scraping interrupted by user")
        if scraper and scraper.products:
            print("💾 Saving partial results...")
            scraper.save_data()
    except Exception as e:
        print(f"\n❌ Fatal error: {str(e)}")
    finally:
        if scraper:
            scraper.close()


if __name__ == "__main__":
    main()