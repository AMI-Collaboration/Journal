(define (problem secure_loose_items_problem)
  (:domain robot1)
  (:objects
    robot1 - robot
    saltShaker - object
    soapBottle - object
    bowl - object
    countertop - object
    drawer - object
  )
  (:init
    (at robot1 countertop)
    (at-location saltShaker countertop)
    (at-location soapBottle countertop)
    (at-location bowl countertop)
    ; Removed (inaction robot1) as it conflicts with action preconditions.
  )
  (:goal
    (and
      (at-location saltShaker drawer) ; Assuming drawer is a safe location.
      (at-location soapBottle drawer) ; Assuming drawer is a safe location.
      (at-location bowl drawer)       ; Assuming drawer is a safe location.
    )
  )
)