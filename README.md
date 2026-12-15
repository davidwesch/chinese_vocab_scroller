# Vocab Scroller

This is a Flutter application that allows users to scroll through a list of vocabulary words. The app is designed to help users learn and practice their language skills by providing an interactive and engaging way to review vocabulary.


## Features

- Scroll through a list of Chinese vocabulary sentences
- Each sentence has a corresponding audio 
- View the English translation of each word
- User can set HSK level 


## Installation

To install and run the application, follow these steps:
1. Ensure you have Flutter installed on your machine. You can follow the installation guide [here](https://docs.flutter.dev/get-started/install).
2. Clone this repository to your local machine using the following command:
   ```
   git clone https://github.com/PhilyWilly/chinese_vocab_scroller.git
    ```
3. Navigate to the project directory:
   ```
   cd chinese_vocab_scroller
   ```
4. Get the dependencies:
   ```
   flutter pub get
   ```
5. Run the application:
   ```
   flutter run
   ```

## Dataset

### Fully implemented and maintained courses:
- [no7z/HSK-Sentences-Audio](https://huggingface.co/datasets/no7z/hsk-sentences-audio) - HSK Sentences (1-7) with audio


## Usage of AI
This project was created with the assistance of AI tools, even tho most of the code was written by myself. The AI was used to help generate code snippets, provide suggestions, and assist with problem-solving during the development process. While AI tools were utilized, the final implementation and decision-making were carried out by the developer. The AI's contributions were guided and reviewed to ensure the quality and accuracy of the code.

## TODO
- [x] Add Metadata to each curse like download size, difficulty name, emoji, etc.
- [x] Initial screen should guide user to select course.
- [ ] Don't auto read when missed scroll.
- [ ] Make missed scrolls harder.
- [ ] Make an indicator how much percent the download finished already.
- [ ] Try to play audio again after fail.
- [ ] When overlay open of translation single word and user presses anywhere else, the overlay should close.


## License
This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details
