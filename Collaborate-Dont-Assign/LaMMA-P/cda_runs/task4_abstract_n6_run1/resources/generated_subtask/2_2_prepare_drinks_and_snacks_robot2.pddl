(define (problem prepare_drinks_and_snacks_robot2)
  (:domain robot2)
  (:objects
    robot2 - robot
    coffeeMachine - object
    wineBottle - object
    counterTop - object
    startinglocation - object
  )
  (:init
    (at robot2 startinglocation)
    (at-location coffeeMachine counterTop)
    (inaction robot2)
  )
  (:goal
      (and 
        (drinks-and-snacks-prepared) 
        (not(inaction robot2))
      )
  )
)